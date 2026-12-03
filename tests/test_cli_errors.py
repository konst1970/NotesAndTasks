"""Actual CLI error, audit and headless contracts; no personal data is used."""

import json
import sqlite3
import subprocess
import sys
from uuid import UUID

import pytest

from tests.test_cli import invoke, success
from tests.test_tasks import api, clock, database, service, f1, f2, snapshot


def error(process, status, code):
    assert process.returncode == status, process.stdout + process.stderr
    assert process.stderr == ""
    envelope = json.loads(process.stdout)
    assert set(envelope) == {"ok", "error"}
    assert envelope["ok"] is False
    assert set(envelope["error"]) == {"code", "message"}
    assert envelope["error"]["code"] == code
    assert envelope["error"]["message"]
    assert "Traceback" not in process.stdout


@pytest.mark.parametrize("arguments", [
    ("unknown",), ("note", "unknown"), ("note",), ("task",), ("note", "create"),
    ("note", "get", "not-a-uuid"), ("task", "get", "not-a-uuid"),
    ("task", "create", "--title", "Valid", "--priority", "URGENT"),
    ("task", "status", str(UUID(int=101)), "BLOCKED"),
    ("task", "create", "--title", "Valid", "--due-date", "2026-02-30"),
    ("task", "list", "--due-from", "2026-12-10T12:00:00"),
    ("task", "list", "--due-to", "20261210"),
    ("task", "due-date", str(UUID(int=101))),
    ("task", "due-date", str(UUID(int=101)), "--date", "2026-12-15", "--clear"),
    ("task", "update", str(UUID(int=101)), "--due-date", "2026-12-15", "--clear-due-date"),
    ("note", "update", str(UUID(int=1)), "--tag", "new", "--clear-tags"),
    ("task", "link", str(UUID(int=101))), ("note", "tag-add", str(UUID(int=1))),
    ("note", "list", "--unknown-option"),
], ids=["unknown-entity", "unknown-action", "missing-note-action", "missing-task-action", "missing-title",
        "note-id", "task-id", "priority", "status", "impossible-date", "date-time", "noncanonical-date",
        "missing-deadline-choice", "deadline-conflict", "patch-deadline-conflict", "tags-conflict",
        "missing-link-source", "missing-tag", "unknown-option"])
def test_wire_errors_do_not_execute_or_mutate_core(database, f2, arguments):
    """TC-I01 negatives: syntax/conversion failures precede application execution."""
    before = snapshot(database)
    error(invoke(database, *arguments), 2, "INVALID_ARGUMENT")
    assert snapshot(database) == before
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM audit_records").fetchone()[0] == 0


def test_missing_global_configuration_creates_no_default_store(database):
    process = subprocess.run([sys.executable, "-m", "notesandtasks", "--json", "note", "list"],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
    error(process, 2, "INVALID_ARGUMENT")
    assert "--db" in process.stdout and "--timezone" in process.stdout
    assert not database.exists()


def test_invalid_timezone_is_explicit_before_operation(database, f2):
    before = snapshot(database)
    error(invoke(database, "task", "list", global_options=("--timezone", "Invalid/Zone")), 2, "INVALID_ARGUMENT")
    assert snapshot(database) == before


def test_reversed_range_is_rejected_by_shared_service(database, f2):
    before = snapshot(database)
    error(invoke(database, "task", "list", "--due-from", "2026-12-11", "--due-to", "2026-12-09"), 2, "INVALID_ARGUMENT")
    assert snapshot(database) == before
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT configuration, operation, outcome FROM audit_records").fetchall() == [
            ("CLI", "list_tasks", "FAILURE")]


@pytest.mark.parametrize("invalid", [False, True], ids=["success", "rejected"])
def test_cli_audit_correlation_is_real_private_and_accurate(database, f1, f2, invalid):
    before = snapshot(database)
    correlation = UUID(int=900)
    process = invoke(database, "note", "update", f1[0], "--title", " " if invalid else "PrivateTitleSentinel",
                     global_options=("--correlation-id", correlation))
    if invalid:
        error(process, 2, "INVALID_ARGUMENT")
        assert snapshot(database) == before
    else:
        success(process)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        rows = [dict(row) for row in connection.execute("SELECT * FROM audit_records")]
    assert len(rows) == 1
    row = rows[0]
    assert row["configuration"] == "CLI" and row["operation"] == "update_note"
    assert row["correlation_id"] == str(correlation)
    assert row["outcome"] == ("FAILURE" if invalid else "SUCCESS")
    assert json.loads(row["entity_ids"]) == ([] if invalid else [str(f1[0])])
    assert "PrivateTitleSentinel" not in repr(rows)


def test_local_storage_failure_is_explicit_without_false_success(tmp_path):
    error(invoke(tmp_path, "note", "list"), 1, "OPERATIONAL_ERROR")


@pytest.mark.parametrize("audit_unavailable", [False, True], ids=["domain-storage-failure", "audit-storage-failure"])
def test_failed_storage_operation_preserves_state(database, f1, f2, audit_unavailable):
    with sqlite3.connect(database) as connection:
        if audit_unavailable:
            connection.executescript("CREATE TRIGGER fail_audit BEFORE INSERT ON audit_records BEGIN "
                                     "SELECT RAISE(FAIL, 'synthetic audit failure'); END;")
        else:
            connection.executescript("CREATE TRIGGER fail_note AFTER UPDATE ON notes BEGIN "
                                     "SELECT RAISE(FAIL, 'synthetic note failure'); END;")
    before = snapshot(database)
    process = invoke(database, "note", "update", f1[0], "--title", "Must roll back")
    error(process, 1, "AUDIT_ERROR" if audit_unavailable else "OPERATIONAL_ERROR")
    assert snapshot(database) == before
    with sqlite3.connect(database) as connection:
        rows = connection.execute("SELECT configuration, operation, outcome FROM audit_records").fetchall()
    assert rows == ([] if audit_unavailable else [("CLI", "update_note", "FAILURE")])


@pytest.mark.parametrize("case", ["invalid", "not-found", "storage"])
def test_human_errors_use_stderr_and_meaningful_exit(database, tmp_path, f2, case):
    target = tmp_path if case == "storage" else database
    arguments = {"invalid": ("note", "create", "--title", " "),
                 "not-found": ("task", "get", UUID(int=999)), "storage": ("note", "list")}[case]
    process = invoke(target, *arguments, json_output=False)
    assert process.returncode == {"invalid": 2, "not-found": 3, "storage": 1}[case]
    assert process.stdout == ""
    assert process.stderr.startswith("Error [") and "Traceback" not in process.stderr


def test_literal_json_flag_query_does_not_change_output_mode(database, f1, f2):
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE notes SET content = '--json literal data' WHERE id = ?", (str(f1[0]),))
    before = snapshot(database)
    process = invoke(database, "note", "search", "--", "--json", json_output=False)
    assert process.returncode == 0 and process.stderr == ""
    assert str(f1[0]) in process.stdout and "--json literal data" in process.stdout
    assert not process.stdout.startswith('{"ok"')
    assert snapshot(database) == before


def test_invalid_correlation_is_rejected_as_uuid_before_execution(database, f2):
    before = snapshot(database)
    process = invoke(database, "note", "list", global_options=("--correlation-id", "not-a-uuid"))
    error(process, 2, "INVALID_ARGUMENT")
    assert "UUID" in json.loads(process.stdout)["error"]["message"]
    assert snapshot(database) == before
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM audit_records").fetchone()[0] == 0
