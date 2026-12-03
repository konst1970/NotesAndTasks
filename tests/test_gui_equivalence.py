"""TC-COV-GUI-01..21: real controls compared with independent core execution."""

from datetime import date
import importlib
import sqlite3

import pytest

from tests.test_gui import gui_root, ui, click, put, select, task_open
from tests.test_tasks import api, clock, database, service, f1, f2, snapshot
from tests.test_cli_equivalence import normalized_state


@pytest.mark.parametrize("requirement", range(1, 22), ids=lambda number: f"TC-COV-GUI-{number:02d}")
def test_real_gui_and_direct_core_have_equivalent_persisted_state(ui, database, tmp_path, api, clock, f1, f2, requirement):
    reference = tmp_path / "direct.sqlite3"
    with sqlite3.connect(database) as source, sqlite3.connect(reference) as target:
        source.backup(target)
    notes_api = importlib.import_module("notesandtasks.notes")
    notes = notes_api.NotesService(reference, clock=clock)
    tasks = api.TasksService(reference, calendar_timezone="Europe/Kyiv", clock=clock)
    click(ui, "note.refresh")
    select(ui, "note", f1[0])
    task_open(ui, f2[0])
    ui.confirm = lambda *args: True
    cases = [
        (lambda: notes.create_note(notes_api.CreateNote(title="Synthetic", content="Текст")),
         [("click", "note.new", None), ("put", "note.title", "Synthetic"), ("put", "note.content", "Текст"), ("click", "note.create", None)], "create_note"),
        (lambda: notes.update_note(f1[0], notes_api.UpdateNote(title="Changed")),
         [("put", "note.title", "Changed"), ("click", "note.save", None)], "update_note"),
        (lambda: notes.delete_note(f1[0]), [("click", "note.delete", None)], "delete_note"),
        (lambda: notes.get_note(f1[0]), [("select", "note", f1[0])], "get_note"),
        (lambda: notes.list_notes(), [("click", "note.refresh", None)], "list_notes"),
        (lambda: notes.search_notes("REVIEW"), [("put", "note.query", "REVIEW"), ("click", "note.search", None)], "search_notes"),
        (lambda: notes.add_tag(f1[0], " NEW "), [("put", "note.tag", " NEW "), ("click", "note.tag-add", None)], "add_tag"),
        (lambda: notes.archive_note(f1[0]), [("click", "note.archive", None)], "archive_note"),
        (lambda: tasks.create_task(api.CreateTask(title="Synthetic", priority=api.Priority.HIGH, note_id=f1[0], due_date=date(2026,12,15))),
         [("click", "task.new", None), ("put", "task.title", "Synthetic"), ("put", "task.priority", "HIGH"),
          ("put", "task.note-id", f1[0]), ("put", "task.due-date", "2026-12-15"), ("click", "task.create", None)], "create_task"),
        (lambda: tasks.update_task(f2[0], api.UpdateTask(title="Changed", description="Текст")),
         [("put", "task.title", "Changed"), ("put", "task.description", "Текст"), ("click", "task.save", None)], "update_task"),
        (lambda: tasks.delete_task(f2[0]), [("click", "task.delete", None)], "delete_task"),
        (lambda: tasks.get_task(f2[0]), [("select", "task", f2[0])], "get_task"),
        (lambda: tasks.list_tasks(status=api.Status.TODO, priority=api.Priority.HIGH),
         [("put", "task.filter-status", "TODO"), ("put", "task.filter-priority", "HIGH"), ("click", "task.filter", None)], "list_tasks"),
        (lambda: tasks.search_tasks("REVIEW"), [("put", "task.query", "REVIEW"), ("click", "task.search", None)], "search_tasks"),
        (lambda: tasks.set_priority(f2[0], api.Priority.LOW), [("put", "task.priority", "LOW"), ("click", "task.apply-priority", None)], "set_priority"),
        (lambda: tasks.set_due_date(f2[0], None), [("put", "task.due-date", ""), ("click", "task.apply-due-date", None)], "set_due_date"),
        (lambda: tasks.set_status(f2[0], api.Status.DONE), [("put", "task.status", "DONE"), ("click", "task.apply-status", None)], "set_status"),
        (lambda: tasks.list_overdue(date(2026,12,10)), [("put", "task.reference-date", "2026-12-10"), ("click", "task.overdue", None)], "list_overdue"),
        (lambda: tasks.link_task(f2[0], f1[1]), [("put", "task.note-id", f1[1]), ("click", "task.link", None)], "link_task"),
        (lambda: tasks.tasks_for_note(f1[0]), [("click", "note.tasks", None)], "tasks_for_note"),
        (lambda: tasks.task_summary(date(2026,12,10)), [("put", "task.reference-date", "2026-12-10"), ("click", "task.summary", None)], "task_summary"),
    ]
    direct, actions, operation = cases[requirement - 1]
    try:
        direct()
    finally:
        notes.close()
        tasks.close()
    for action, name, value in actions:
        if action == "click":
            click(ui, name)
        elif action == "put":
            put(ui, name, value)
        else:
            select(ui, name, value)
    assert not ui.message.get().startswith("Error:")
    ids = {str(value) for value in (*f1, *f2)}
    assert normalized_state(snapshot(database), ids) == normalized_state(snapshot(reference), ids)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM audit_records WHERE configuration='GUI' AND operation=? AND outcome='SUCCESS'", (operation,)).fetchone()[0] >= 1
