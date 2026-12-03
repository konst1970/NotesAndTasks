"""Core audit acceptance: durable metadata, privacy, correlation and atomic failure."""

from datetime import date, datetime, timezone
import importlib
import json
import sqlite3
import subprocess
import sys
from uuid import UUID

import pytest

from tests.test_events import note_api, event_rows
from tests.test_tasks import api, clock, database, service, f1, f2, snapshot
from tests.test_notes import snapshot as note_snapshot


@pytest.fixture
def audit_api():
    return importlib.import_module("notesandtasks.audit")


@pytest.fixture
def notes(note_api, database, clock):
    instance = note_api.NotesService(database, clock=clock, audit_clock=clock)
    yield instance
    instance.close()


def audit_rows(database):
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute("SELECT * FROM audit_records ORDER BY rowid")]


def test_success_and_rejection_are_durable_private_and_correlated(audit_api, note_api, notes, database, clock):
    """TC-Q06 core: success/failure metadata with no note content or raw arguments."""
    correlation = UUID(int=700)
    context = audit_api.OperationContext(configuration="CLI", correlation_id=correlation)
    with audit_api.operation_context(context):
        note = notes.create_note(note_api.CreateNote(
            title="PrivateTitleSentinel", content="PrivateContentSentinel", tags=("PrivateTagSentinel",),
        ))
        with pytest.raises(ValueError):
            notes.create_note(note_api.CreateNote(title=" ", content="RejectedContentSentinel"))
    rows = audit_rows(database)
    assert len(rows) == 2
    assert len({UUID(row["id"]) for row in rows}) == 2
    for row in rows:
        assert row["timestamp"] == clock.instant.isoformat()
        assert datetime.fromisoformat(row["timestamp"]).utcoffset().total_seconds() == 0
        assert row["configuration"] == "CLI"
        assert row["operation"] == "create_note"
        assert row["correlation_id"] == str(correlation)
        assert row["policy_decision"] is row["processing_status"] is None
    assert rows[0]["outcome"] == "SUCCESS"
    assert rows[0]["error_type"] is None
    assert json.loads(rows[0]["entity_ids"]) == [str(note.id)]
    assert json.loads(rows[0]["event_ids"]) == [event_rows(database)[0][0]]
    assert rows[1]["outcome"] == "FAILURE"
    assert rows[1]["error_type"] == "ValidationError"
    assert json.loads(rows[1]["entity_ids"]) == json.loads(rows[1]["event_ids"]) == []
    assert "Sentinel" not in repr(rows)
    notes.close()
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM audit_records").fetchone()[0] == 2


def test_nested_core_calls_produce_one_public_operation_record(audit_api, note_api, notes, database):
    note = notes.create_note(note_api.CreateNote(title="Synthetic note"))
    notes.add_tag(note.id, "work")  # Internally calls get_note and update_note.
    rows = audit_rows(database)
    assert [row["operation"] for row in rows] == ["create_note", "add_tag"]
    assert rows[0]["configuration"] == rows[1]["configuration"] == "core"
    assert UUID(rows[0]["correlation_id"]) != UUID(rows[1]["correlation_id"])
    assert json.loads(rows[1]["entity_ids"]) == [str(note.id)]


def test_context_scope_restores_previous_metadata(audit_api, note_api, notes, database):
    outer = audit_api.OperationContext(configuration="CHAT", correlation_id=UUID(int=701))
    inner = audit_api.OperationContext(configuration="MCP", correlation_id=UUID(int=702))
    with audit_api.operation_context(outer):
        notes.list_notes()
        with audit_api.operation_context(inner):
            with pytest.raises(LookupError):
                notes.get_note(UUID(int=999))
        notes.list_notes()
    notes.list_notes()
    rows = audit_rows(database)
    assert [row["configuration"] for row in rows] == ["CHAT", "MCP", "CHAT", "core"]
    assert [row["correlation_id"] for row in rows[:3]] == [str(UUID(int=i)) for i in (701, 702, 701)]
    assert json.loads(rows[1]["entity_ids"]) == []


def test_failed_success_audit_rolls_back_note_and_event(audit_api, note_api, notes, database):
    """Audit and domain success must commit together; a failed audit cannot report success."""
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "CREATE TRIGGER fail_success_audit BEFORE INSERT ON audit_records "
            "WHEN NEW.outcome = 'SUCCESS' BEGIN SELECT RAISE(FAIL, 'injected audit failure'); END;"
        )
    before_notes, before_events = note_snapshot(database), event_rows(database)
    with pytest.raises(sqlite3.IntegrityError, match="injected audit failure"):
        notes.create_note(note_api.CreateNote(title="Must roll back"))
    assert note_snapshot(database) == before_notes
    assert event_rows(database) == before_events
    rows = audit_rows(database)
    assert len(rows) == 1 and rows[0]["outcome"] == "FAILURE"
    assert json.loads(rows[0]["entity_ids"]) == json.loads(rows[0]["event_ids"]) == []


def test_unavailable_audit_fails_closed_and_connection_recovers(audit_api, note_api, notes, database):
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "CREATE TRIGGER fail_all_audit BEFORE INSERT ON audit_records "
            "BEGIN SELECT RAISE(FAIL, 'audit unavailable'); END;"
        )
    before_notes, before_events = note_snapshot(database), event_rows(database)
    with pytest.raises(audit_api.AuditError, match="audit"):
        notes.create_note(note_api.CreateNote(title="Must not commit"))
    assert note_snapshot(database) == before_notes
    assert event_rows(database) == before_events
    assert audit_rows(database) == []
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER fail_all_audit")
    note = notes.create_note(note_api.CreateNote(title="Recovery"))
    assert len(audit_rows(database)) == 1
    assert note_snapshot(database)[0][0] == str(note.id)


CORE_OPERATIONS = [
    ("notes", name) for name in ("create_note", "get_note", "update_note", "delete_note", "list_notes",
        "search_notes", "add_tag", "remove_tag", "archive_note", "restore_note")
] + [("tasks", name) for name in ("create_task", "get_task", "update_task", "delete_task", "list_tasks",
        "search_tasks", "set_priority", "set_due_date", "set_status", "link_task", "unlink_task",
        "tasks_for_note", "list_overdue", "task_summary")]


def invoke_core(actor, operation, invalid, note_api, api, f1, f2):
    unknown = UUID(int=999)
    note_id, task_id = (unknown if invalid else f1[0]), (unknown if invalid else f2[0])
    calls = {
        "create_note": ((note_api.CreateNote(title=" " if invalid else "PrivateSentinel"),), {}),
        "get_note": ((note_id,), {}), "delete_note": ((note_id,), {}),
        "update_note": ((f1[0], note_api.UpdateNote(title=" " if invalid else "PrivateSentinel")), {}),
        "list_notes": ((), {"include_archived": "false" if invalid else True}),
        "search_notes": ((None if invalid else "review",), {}),
        "add_tag": ((f1[0], "" if invalid else "PrivateSentinel"), {}),
        "remove_tag": ((f1[0], "" if invalid else "work"), {}),
        "archive_note": ((note_id,), {}), "restore_note": ((note_id,), {}),
        "create_task": ((api.CreateTask(title=" " if invalid else "PrivateSentinel", note_id=f1[0]),), {}),
        "get_task": ((task_id,), {}), "delete_task": ((task_id,), {}),
        "update_task": ((f2[0], api.UpdateTask(title=" " if invalid else "PrivateSentinel")), {}),
        "list_tasks": ((), {"status": "invalid" if invalid else api.Status.TODO}),
        "search_tasks": ((None if invalid else "review",), {}),
        "set_priority": ((f2[0], "invalid" if invalid else api.Priority.LOW), {}),
        "set_due_date": ((f2[0], "2026-02-30" if invalid else date(2026, 12, 15)), {}),
        "set_status": ((f2[0], "invalid" if invalid else api.Status.DONE), {}),
        "link_task": ((f2[4], unknown if invalid else f1[1]), {}),
        "unlink_task": ((task_id,), {}), "tasks_for_note": ((note_id,), {}),
        "list_overdue": (("invalid" if invalid else date(2026, 12, 10),), {}),
        "task_summary": (("invalid" if invalid else date(2026, 12, 10),), {}),
    }
    arguments, keywords = calls[operation]
    return getattr(actor, operation)(*arguments, **keywords)


@pytest.mark.parametrize("entity, operation", CORE_OPERATIONS, ids=[name for _, name in CORE_OPERATIONS])
@pytest.mark.parametrize("invalid", [False, True], ids=["success", "rejected"])
def test_every_core_operation_has_accurate_audit(audit_api, note_api, api, notes, service,
                                               database, f1, f2, entity, operation, invalid):
    """TC-Q06 core matrix; labels simulate caller metadata, not actual adapter execution."""
    before = snapshot(database)
    context = audit_api.OperationContext(configuration="TEST", correlation_id=UUID(int=800))
    actor = notes if entity == "notes" else service
    with audit_api.operation_context(context):
        if invalid:
            with pytest.raises((ValueError, LookupError)) as error:
                invoke_core(actor, operation, invalid, note_api, api, f1, f2)
        else:
            result = invoke_core(actor, operation, invalid, note_api, api, f1, f2)
    rows = audit_rows(database)
    assert len(rows) == 1
    row = rows[0]
    assert UUID(row["id"])
    assert row["configuration"] == "TEST"
    assert row["correlation_id"] == str(UUID(int=800))
    assert row["operation"] == operation
    assert datetime.fromisoformat(row["timestamp"]).utcoffset().total_seconds() == 0
    assert row["outcome"] == ("FAILURE" if invalid else "SUCCESS")
    if invalid:
        assert row["error_type"] == type(error.value).__name__
        assert json.loads(row["entity_ids"]) == json.loads(row["event_ids"]) == []
        assert snapshot(database) == before
    else:
        expected = {
            "delete_note": [f1[0], *f2[:3]], "list_notes": f1,
            "search_notes": f1[:2], "list_tasks": [f2[0], f2[4], f2[6]],
            "search_tasks": [f2[0], f2[5], f2[6]], "tasks_for_note": f2[:3],
            "list_overdue": [f2[0], f2[5]], "task_summary": [],
        }.get(operation)
        if expected is None:
            expected = [result.id]
        assert {UUID(value) for value in json.loads(row["entity_ids"])} == set(expected)
        assert row["error_type"] is None
        assert json.loads(row["event_ids"]) == ([event_rows(database)[0][0]] if operation == "create_note" else [])
    assert "PrivateSentinel" not in repr(rows)


def test_event_policy_metadata_can_be_correlated_without_running_agent(audit_api, note_api, api, notes, service, database):
    """Foundation only: trusted metadata propagation, not policy or processing acceptance."""
    note = notes.create_note(note_api.CreateNote(title="Synthetic event source"))
    event_id = UUID(event_rows(database)[0][0])
    context = audit_api.OperationContext(
        configuration="AGENT", correlation_id=UUID(int=801), event_id=event_id,
        policy_decision="ALLOW", processing_status="PROCESSING",
    )
    with audit_api.operation_context(context):
        task = service.create_task(api.CreateTask(title="Synthetic task", note_id=note.id))
        with pytest.raises(ValueError):
            service.create_task(api.CreateTask(title=" "))
    rows = audit_rows(database)[1:]
    assert len(rows) == 2
    for row in rows:
        assert row["correlation_id"] == str(UUID(int=801))
        assert row["policy_decision"] == "ALLOW"
        assert row["processing_status"] == "PROCESSING"
        assert json.loads(row["event_ids"]) == [str(event_id)]
    assert rows[0]["outcome"] == "SUCCESS"
    assert json.loads(rows[0]["entity_ids"]) == [str(task.id)]
    assert rows[1]["outcome"] == "FAILURE"
    assert json.loads(rows[1]["entity_ids"]) == []
    assert event_rows(database)[0][4] == "PENDING"  # No agent processing was performed.


@pytest.mark.parametrize(
    "fields, field",
    [({"configuration": ""}, "configuration"), ({"configuration": " "}, "configuration"),
     ({"configuration": None}, "configuration"), ({"correlation_id": None}, "correlation_id"),
     ({"correlation_id": "unparsed"}, "correlation_id"), ({"event_id": "unparsed"}, "event_id"),
     ({"policy_decision": 42}, "policy_decision"), ({"policy_decision": " "}, "policy_decision"),
     ({"processing_status": 42}, "processing_status"), ({"processing_status": " "}, "processing_status")],
)
def test_invalid_context_is_rejected_before_mutation(audit_api, note_api, notes, database, fields, field):
    before_notes, before_events = note_snapshot(database), event_rows(database)
    with pytest.raises(ValueError, match=field):
        with audit_api.operation_context(audit_api.OperationContext(**fields)):
            notes.create_note(note_api.CreateNote(title="Must not execute"))
    assert note_snapshot(database) == before_notes
    assert event_rows(database) == before_events
    assert audit_rows(database) == []


@pytest.mark.parametrize("context", [None, "unparsed"])
def test_context_requires_typed_input(audit_api, notes, database, context):
    with pytest.raises(ValueError, match="context"):
        with audit_api.operation_context(context):
            notes.list_notes()
    assert audit_rows(database) == []


@pytest.mark.parametrize("bad_clock", ["naive", "unavailable"])
def test_invalid_audit_clock_fails_closed(audit_api, note_api, database, bad_clock):
    def audit_clock():
        if bad_clock == "unavailable":
            raise RuntimeError("Synthetic clock failure")
        return datetime(2026, 12, 10)
    notes = note_api.NotesService(database, audit_clock=audit_clock)
    before_notes, before_events = note_snapshot(database), event_rows(database)
    try:
        with pytest.raises(audit_api.AuditError, match="audit clock"):
            notes.create_note(note_api.CreateNote(title="Must not commit"))
    finally:
        notes.close()
    assert note_snapshot(database) == before_notes
    assert event_rows(database) == before_events
    assert audit_rows(database) == []


def test_process_death_after_success_audit_insert_is_atomic(note_api, notes, database):
    """NFR-06 / DR-04: die after all inserts but before the shared commit."""
    notes.create_note(note_api.CreateNote(title="Previously committed"))
    before_notes, before_events, before_audit = note_snapshot(database), event_rows(database), audit_rows(database)
    notes.close()
    code = '''
from pathlib import Path
import os, sys
from notesandtasks.notes import NotesService, CreateNote
service = NotesService(Path(sys.argv[1]))
service._connection.create_function("injected_crash", 0, lambda: os._exit(88))
service._connection.execute("CREATE TRIGGER crash_after_audit AFTER INSERT ON audit_records WHEN NEW.outcome = 'SUCCESS' BEGIN SELECT injected_crash(); END;")
service.create_note(CreateNote(title="Uncommitted note"))
raise AssertionError("Crash injection did not execute")
'''
    child = subprocess.run([sys.executable, "-c", code, str(database)], capture_output=True, text=True, timeout=15)
    assert child.returncode == 88, child.stderr
    assert note_snapshot(database) == before_notes
    assert event_rows(database) == before_events
    assert audit_rows(database) == before_audit
