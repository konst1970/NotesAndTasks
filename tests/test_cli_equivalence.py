"""FR-01..FR-21 CLI/core comparisons using separate restored SQLite databases."""

from dataclasses import fields, is_dataclass
from datetime import date, datetime
from enum import Enum
import importlib
import json
import sqlite3
from uuid import UUID

import pytest

from tests.test_cli import invoke, success
from tests.test_tasks import api, clock, database, service, f1, f2, snapshot


def plain(value):
    """Test-side conversion from typed core results; never call the CLI serializer."""
    if is_dataclass(value):
        return {field.name: plain(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, dict):
        return {key.value if isinstance(key, Enum) else key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def normalized_result(value, fixture_ids, field=None):
    if isinstance(value, dict):
        return {key: normalized_result(item, fixture_ids, key) for key, item in value.items()}
    if isinstance(value, list):
        return [normalized_result(item, fixture_ids) for item in value]
    if value is not None and field in ("id", "note_id"):
        assert UUID(value)
        return value if value in fixture_ids else "<generated-id>"
    if value is not None and field in ("created_at", "updated_at", "completed_at"):
        assert datetime.fromisoformat(value).utcoffset().total_seconds() == 0
        return "<UTC-timestamp>"
    return value


def normalized_state(state, fixture_ids):
    normalized = {}
    for entity, rows in state.items():
        records = []
        for row in rows:
            record = list(row)
            for index in ((0,) if entity == "notes" else (0, 1)):
                if record[index] is not None:
                    assert UUID(record[index])
                    record[index] = record[index] if record[index] in fixture_ids else "<generated-id>"
            for index in ((4, 5) if entity == "notes" else (7, 8, 9)):
                if record[index] is not None:
                    assert datetime.fromisoformat(record[index]).utcoffset().total_seconds() == 0
                    record[index] = "<UTC-timestamp>"
            records.append(tuple(record))
        normalized[entity] = sorted(records, key=lambda row: (row[0], json.dumps(row[1:], ensure_ascii=False)))
    return normalized


@pytest.mark.parametrize("requirement", range(1, 22), ids=lambda number: f"TC-COV-CLI-{number:02d}")
def test_cli_matches_direct_core_result_and_persisted_state(api, database, tmp_path, clock, f1, f2, requirement):
    """TC-Q01 CLI portion: normalize only generated identifiers and invariant-checked UTC instants."""
    reference = tmp_path / "direct-core.sqlite3"
    with sqlite3.connect(database) as source, sqlite3.connect(reference) as target:
        source.backup(target)
    note_api = importlib.import_module("notesandtasks.notes")
    notes = note_api.NotesService(reference, clock=clock)
    tasks = api.TasksService(reference, calendar_timezone="Europe/Kyiv", clock=clock)
    cases = [
        (("note", "create", "--title", "Synthetic note", "--tag", " Work ", "--tag", "work"),
         lambda: notes.create_note(note_api.CreateNote(title="Synthetic note", tags=(" Work ", "work"))), "create_note"),
        (("note", "update", f1[0], "--title", "Changed", "--content", "Огляд", "--tag", "NEW"),
         lambda: notes.update_note(f1[0], note_api.UpdateNote(title="Changed", content="Огляд", tags=("NEW",))), "update_note"),
        (("note", "delete", f1[0]), lambda: notes.delete_note(f1[0]), "delete_note"),
        (("note", "get", f1[1]), lambda: notes.get_note(f1[1]), "get_note"),
        (("note", "list", "--include-archived"), lambda: notes.list_notes(include_archived=True), "list_notes"),
        (("note", "search", "REVIEW", "--tag", "research"), lambda: notes.search_notes("REVIEW", tag="research"), "search_notes"),
        (("note", "tag-add", f1[0], " NEW "), lambda: notes.add_tag(f1[0], " NEW "), "add_tag"),
        (("note", "restore", f1[2]), lambda: notes.restore_note(f1[2]), "restore_note"),
        (("task", "create", "--title", "Synthetic task", "--priority", "HIGH", "--due-date", "2026-12-15", "--note-id", f1[0]),
         lambda: tasks.create_task(api.CreateTask(title="Synthetic task", priority=api.Priority.HIGH,
                                                due_date=date(2026, 12, 15), note_id=f1[0])), "create_task"),
        (("task", "update", f2[0], "--title", "Changed", "--description", "Текст", "--priority", "LOW", "--status", "DONE"),
         lambda: tasks.update_task(f2[0], api.UpdateTask(title="Changed", description="Текст",
                                                      priority=api.Priority.LOW, status=api.Status.DONE)), "update_task"),
        (("task", "delete", f2[0]), lambda: tasks.delete_task(f2[0]), "delete_task"),
        (("task", "get", f2[1]), lambda: tasks.get_task(f2[1]), "get_task"),
        (("task", "list", "--status", "TODO", "--priority", "HIGH", "--due-from", "2026-12-09", "--due-to", "2026-12-11"),
         lambda: tasks.list_tasks(status=api.Status.TODO, priority=api.Priority.HIGH,
                                  due_from=date(2026, 12, 9), due_to=date(2026, 12, 11)), "list_tasks"),
        (("task", "search", "REVIEW"), lambda: tasks.search_tasks("REVIEW"), "search_tasks"),
        (("task", "priority", f2[0], "LOW"), lambda: tasks.set_priority(f2[0], api.Priority.LOW), "set_priority"),
        (("task", "due-date", f2[0], "--clear"), lambda: tasks.set_due_date(f2[0], None), "set_due_date"),
        (("task", "status", f2[0], "DONE"), lambda: tasks.set_status(f2[0], api.Status.DONE), "set_status"),
        (("task", "overdue", "--reference-date", "2026-12-10"), lambda: tasks.list_overdue(date(2026, 12, 10)), "list_overdue"),
        (("task", "link", f2[0], f1[1]), lambda: tasks.link_task(f2[0], f1[1]), "link_task"),
        (("task", "for-note", f1[0]), lambda: tasks.tasks_for_note(f1[0]), "tasks_for_note"),
        (("task", "summary", "--reference-date", "2026-12-10"), lambda: tasks.task_summary(date(2026, 12, 10)), "task_summary"),
    ]
    arguments, direct, operation = cases[requirement - 1]
    try:
        expected_result = plain(direct())
    finally:
        tasks.close()
        notes.close()
    actual_result = success(invoke(database, *arguments))
    fixture_ids = {str(value) for value in (*f1, *f2)}
    assert normalized_result(actual_result, fixture_ids) == normalized_result(expected_result, fixture_ids)
    assert normalized_state(snapshot(database), fixture_ids) == normalized_state(snapshot(reference), fixture_ids)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT configuration, operation, outcome FROM audit_records").fetchall() == [
            ("CLI", operation, "SUCCESS")]


@pytest.mark.parametrize("requirement", range(1, 22), ids=lambda number: f"TC-COV-CLI-{number:02d}-negative")
def test_negative_contract_matrix_preserves_all_domain_state(database, f1, f2, requirement):
    unknown = UUID(int=999)
    cases = [
        (("note", "create", "--title", " "), 2), (("note", "update", f1[0], "--title", " "), 2),
        (("note", "delete", unknown), 3), (("note", "get", unknown), 3),
        (("note", "list", "--include-archived=maybe"), 2), (("note", "search"), 2),
        (("note", "tag-add", f1[0], " "), 2), (("note", "archive", unknown), 3),
        (("task", "create", "--title", " "), 2), (("task", "update", f2[0], "--description", "Valid", "--title", " "), 2),
        (("task", "delete", unknown), 3), (("task", "get", unknown), 3),
        (("task", "list", "--due-from", "2026-12-11", "--due-to", "2026-12-09"), 2), (("task", "search"), 2),
        (("task", "priority", f2[0], "URGENT"), 2), (("task", "due-date", f2[0], "--date", "2026-02-30"), 2),
        (("task", "status", f2[0], "BLOCKED"), 2), (("task", "overdue", "--reference-date", "invalid"), 2),
        (("task", "link", unknown, f1[0]), 3), (("task", "for-note", unknown), 3),
        (("task", "summary", "--reference-date", "invalid"), 2),
    ]
    arguments, expected_exit = cases[requirement - 1]
    before = snapshot(database)
    process = invoke(database, *arguments)
    assert process.returncode == expected_exit
    response = json.loads(process.stdout)
    assert response["ok"] is False
    assert response["error"]["code"] == ("NOT_FOUND" if expected_exit == 3 else "INVALID_ARGUMENT")
    assert process.stderr == ""
    assert snapshot(database) == before
