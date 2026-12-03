"""Persistence and data-rule acceptance across independent connections/processes."""

from datetime import datetime, timezone
import importlib
import sqlite3
import subprocess
import sys
from uuid import UUID

import pytest

from tests.test_tasks import api, clock, database, service, f1, f2, snapshot
from tests.test_events import event_rows
from tests.test_audit import audit_rows


@pytest.mark.parametrize("note_index, affected", [(0, {0, 1, 2}), (1, {3, 5})],
                         ids=["TC-N04-N1", "TC-D07-N2"])
def test_note_deletion_unlinks_and_updates_only_related_tasks(service, database, clock, f1, f2, note_index, affected):
    """Approved timestamp correction: unlinking mutates related tasks, not their other fields."""
    before = snapshot(database)
    with pytest.raises(LookupError, match="note not found"):
        service.link_task(f2[4], UUID(int=999))
    assert snapshot(database) == before
    notes = importlib.import_module("notesandtasks.notes").NotesService(database, clock=clock)
    try:
        notes.delete_note(f1[note_index])
    finally:
        notes.close()
    after = snapshot(database)
    assert after["notes"] == [row for row in before["notes"] if row[0] != str(f1[note_index])]
    expected = [(row[0], None, *row[2:8], clock.instant.isoformat(), row[9]) if i in affected else row
                for i, row in enumerate(before["tasks"])]
    assert after["tasks"] == expected
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("unlink", [False, True], ids=["link", "unlink"])
def test_failed_relationship_change_rolls_back(api, service, database, f1, f2, unlink):
    """TC-D03: failure after unrelated changes cannot partially relink a task."""
    with sqlite3.connect(database) as connection:
        connection.executescript(
            f"CREATE TRIGGER fail_link AFTER UPDATE ON tasks WHEN NEW.id = '{f2[0]}' BEGIN "
            f"UPDATE notes SET content = 'Synthetic failure' WHERE id = '{f1[1]}'; "
            "SELECT RAISE(FAIL, 'injected link failure'); END;"
        )
    before = snapshot(database)
    with pytest.raises(sqlite3.IntegrityError, match="injected link failure"):
        if unlink:
            service.unlink_task(f2[0])
        else:
            service.link_task(f2[0], f1[1])
    assert snapshot(database) == before


def test_note_delete_unlink_failure_rolls_back(service, database, f1, f2):
    """TC-D03: interrupt the note-delete / task-unlink window itself."""
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "CREATE TRIGGER fail_unlink AFTER UPDATE OF note_id ON tasks "
            f"WHEN OLD.note_id = '{f1[0]}' AND NEW.note_id IS NULL BEGIN "
            "SELECT RAISE(FAIL, 'injected unlink failure'); END;"
        )
    before = snapshot(database)
    notes = importlib.import_module("notesandtasks.notes").NotesService(database)
    try:
        # SQLite may translate a trigger failure inside a foreign-key action.
        with pytest.raises(sqlite3.IntegrityError, match="injected unlink failure|FOREIGN KEY constraint failed"):
            notes.delete_note(f1[0])
    finally:
        notes.close()
    assert snapshot(database) == before


def test_normal_process_restart_preserves_state(api, database):
    """TC-D04: an actual child process commits both entities and their relationship."""
    code = '''
from datetime import date, datetime, timezone
from pathlib import Path
import sys
from notesandtasks.notes import NotesService, CreateNote, UpdateNote
from notesandtasks.tasks import TasksService, CreateTask, UpdateTask, Priority, Status
stamp = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
notes = NotesService(Path(sys.argv[1]), clock=lambda: stamp)
tasks = TasksService(Path(sys.argv[1]), calendar_timezone="Europe/Kyiv", clock=lambda: stamp)
note = notes.create_note(CreateNote(title="Original"))
task = tasks.create_task(CreateTask(title="Original task", note_id=note.id))
notes.update_note(note.id, UpdateNote(title="План статті", content="Огляд літератури"))
tasks.update_task(task.id, UpdateTask(title="Review literature", description="Review final draft",
    priority=Priority.HIGH, status=Status.DONE, due_date=date(2026, 12, 15)))
tasks.close()
notes.close()
'''
    child = subprocess.run([sys.executable, "-c", code, str(database)], capture_output=True, text=True, timeout=15)
    assert child.returncode == 0, child.stderr
    state = snapshot(database)
    assert len(state["notes"]) == len(state["tasks"]) == 1
    note, task = state["notes"][0], state["tasks"][0]
    assert UUID(note[0]) != UUID(task[0])
    assert note[1:3] == ("План статті", "Огляд літератури")
    assert task[1:7] == (note[0], "Review literature", "Review final draft", "HIGH", "DONE", "2026-12-15")
    assert note[4:6] == ("2026-12-10T12:00:00+00:00",) * 2
    assert task[7:] == ("2026-12-10T12:00:00+00:00",) * 3
    reopened = api.TasksService(database, calendar_timezone="Europe/Kyiv")
    try:
        assert reopened.get_task(UUID(task[0])).note_id == UUID(note[0])
        assert [item.id for item in reopened.tasks_for_note(UUID(note[0]))] == [UUID(task[0])]
    finally:
        reopened.close()
    assert snapshot(database) == state


def test_order_with_out_of_order_inserts_and_timestamp_ties(service, database):
    """TC-D05: actual out-of-order insertion and equal timestamps for both entities."""
    with sqlite3.connect(database) as connection:
        for i in (3, 2, 1):
            stamp = f"2026-12-0{2 if i == 3 else 1}T00:00:00+00:00"
            connection.execute("INSERT INTO notes VALUES (?, ?, '', '[]', ?, ?, 0)",
                               (str(UUID(int=i)), f"Note {i}", stamp, stamp))
            connection.execute("INSERT INTO tasks VALUES (?, NULL, ?, '', 'MEDIUM', 'TODO', NULL, ?, ?, NULL)",
                               (str(UUID(int=i + 100)), f"Task {i}", stamp, stamp))
    before = snapshot(database)
    notes = importlib.import_module("notesandtasks.notes").NotesService(database)
    try:
        for _ in range(2):
            assert [note.id for note in notes.list_notes()] == [UUID(int=i) for i in (1, 2, 3)]
            assert [task.id for task in service.list_tasks()] == [UUID(int=i) for i in (101, 102, 103)]
    finally:
        notes.close()
    assert snapshot(database) == before


def test_existing_stage3_database_is_upgraded_without_changing_domain_data(api, database, clock):
    """Add metadata tables to an actual earlier schema; do not backfill historical triggers."""
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "CREATE TABLE notes (id TEXT PRIMARY KEY, title TEXT NOT NULL, content TEXT NOT NULL, "
            "tags TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
            "archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1))); "
            "CREATE TABLE tasks (id TEXT PRIMARY KEY, note_id TEXT REFERENCES notes(id) ON DELETE SET NULL, "
            "title TEXT NOT NULL, description TEXT NOT NULL, priority TEXT NOT NULL, status TEXT NOT NULL, "
            "due_date TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT);"
        )
        connection.execute("INSERT INTO notes VALUES (?, 'Historical note', '', '[]', ?, ?, 0)",
                           (str(UUID(int=1)), clock.instant.isoformat(), clock.instant.isoformat()))
        connection.execute("INSERT INTO tasks VALUES (?, ?, 'Historical task', '', 'MEDIUM', 'TODO', NULL, ?, ?, NULL)",
                           (str(UUID(int=101)), str(UUID(int=1)), clock.instant.isoformat(), clock.instant.isoformat()))
    before = snapshot(database)
    note_api = importlib.import_module("notesandtasks.notes")
    notes = note_api.NotesService(database, clock=clock)
    tasks = api.TasksService(database, calendar_timezone="Europe/Kyiv", clock=clock)
    try:
        assert snapshot(database) == before
        assert event_rows(database) == []
        assert audit_rows(database) == []
        created = notes.create_note(note_api.CreateNote(title="New committed creation"))
        assert len(event_rows(database)) == 1
        assert event_rows(database)[0][2] == str(created.id)
        assert tasks.get_task(UUID(int=101)).note_id == UUID(int=1)
        after = snapshot(database)
        assert after["tasks"] == before["tasks"]
        assert before["notes"][0] in after["notes"]
    finally:
        tasks.close()
        notes.close()
