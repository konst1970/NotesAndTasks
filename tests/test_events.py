"""Durable note-created event acceptance without running an autonomous agent."""

import importlib
import sqlite3
import subprocess
import sys
from uuid import UUID

import pytest

from tests.test_tasks import clock, database
from tests.test_notes import snapshot as note_snapshot


@pytest.fixture
def note_api():
    return importlib.import_module("notesandtasks.notes")


@pytest.fixture
def notes(note_api, database, clock):
    instance = note_api.NotesService(database, clock=clock)
    yield instance
    instance.close()


def event_rows(database):
    with sqlite3.connect(database) as connection:
        return connection.execute("SELECT id, kind, note_id, created_at, status FROM events ORDER BY note_id").fetchall()


def test_committed_creations_emit_distinct_durable_events(note_api, notes, database, clock):
    """TC-A02: exactly one pending event per committed creation, with no sensitive text."""
    first = notes.create_note(note_api.CreateNote(title="Sensitive title sentinel", content="Sensitive content sentinel"))
    second = notes.create_note(note_api.CreateNote(title="Second note"))
    rows = event_rows(database)
    assert len(rows) == 2
    assert len({UUID(row[0]) for row in rows}) == 2
    assert {row[2] for row in rows} == {str(first.id), str(second.id)}
    for row in rows:
        assert row[1] == "note.created"
        assert row[3:] == (clock.instant.isoformat(), "PENDING")
    assert "Sensitive" not in repr(rows)
    notes.update_note(first.id, note_api.UpdateNote(title="Updated note"))
    notes.close()
    reopened = note_api.NotesService(database, clock=clock)
    try:
        assert event_rows(database) == rows
        reopened.delete_note(first.id)
        assert event_rows(database) == rows  # Retain durable trigger identity for later missing-note handling.
    finally:
        reopened.close()


def test_invalid_creation_commits_no_note_or_event(note_api, notes, database):
    """TC-A02 negative: rejection must not leave a notification behind."""
    before_notes, before_events = note_snapshot(database), event_rows(database)
    with pytest.raises(ValueError, match="title"):
        notes.create_note(note_api.CreateNote(title=" \t"))
    assert note_snapshot(database) == before_notes
    assert event_rows(database) == before_events


@pytest.mark.parametrize("table", ["notes", "events"])
def test_note_and_event_commit_atomically(note_api, notes, database, table):
    """AR-02 / DR-04: either insert failing must roll back both effects."""
    with sqlite3.connect(database) as connection:
        connection.executescript(
            f"CREATE TRIGGER fail_creation AFTER INSERT ON {table} BEGIN "
            "SELECT RAISE(FAIL, 'injected creation failure'); END;"
        )
    before_notes, before_events = note_snapshot(database), event_rows(database)
    with pytest.raises(sqlite3.IntegrityError, match="injected creation failure"):
        notes.create_note(note_api.CreateNote(title="Must roll back"))
    assert note_snapshot(database) == before_notes
    assert event_rows(database) == before_events


def test_process_death_before_commit_preserves_only_committed_effects(note_api, notes, database):
    """AR-02: actual process death after event insertion cannot strand a partial note/event."""
    notes.create_note(note_api.CreateNote(title="Previously committed"))
    before_notes, before_events = note_snapshot(database), event_rows(database)
    notes.close()
    code = '''
from pathlib import Path
import os, sys
from notesandtasks.notes import NotesService, CreateNote
service = NotesService(Path(sys.argv[1]))
service._connection.create_function("injected_crash", 0, lambda: os._exit(87))
service._connection.execute("CREATE TRIGGER crash_after_event AFTER INSERT ON events BEGIN SELECT injected_crash(); END;")
service.create_note(CreateNote(title="Uncommitted note"))
raise AssertionError("Crash injection did not execute")
'''
    child = subprocess.run([sys.executable, "-c", code, str(database)], capture_output=True, text=True, timeout=15)
    assert child.returncode == 87, child.stderr
    assert note_snapshot(database) == before_notes
    assert event_rows(database) == before_events
