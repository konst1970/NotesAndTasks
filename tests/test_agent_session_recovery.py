"""Actual SQLite commit/rollback outcomes survive exceptions in acknowledgement."""

from contextlib import suppress
import sqlite3

import pytest

from notesandtasks.agent_planner import PlanningStopped
from notesandtasks.agent_session import EventSession
from tests.test_mcp_agent_server import seed
from tests.test_tasks import snapshot


class ExitFault:
    def __init__(self, original, mode, after=None):
        self.original, self.mode, self.after = original, mode, after

    def __exit__(self, *exc):
        if self.mode == "commit":
            self.original.__exit__(*exc)
        elif self.mode == "rollback":
            stop = PlanningStopped("OPERATIONAL_ERROR")
            self.original.__exit__(type(stop), stop, None)
        if self.after:
            self.after()
        raise OSError("PrivateCommitSentinel")


def prepared(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    note, event = seed(database)
    owner = EventSession(database, calendar_timezone="Europe/Kyiv")
    binding = owner.begin(event)["result"]["session"]
    assert owner.call("create_task", {"title": "Submit the article", "note_id": note}, binding)["ok"]
    return database, event, owner, binding


def test_exception_after_real_commit_cannot_downgrade_event_or_report_rollback(tmp_path):
    database, event, owner, binding = prepared(tmp_path)
    owner.transaction = ExitFault(owner.transaction, "commit")
    try:
        result = owner.complete(binding)
        assert result["ok"] and result["result"]["status"] == "COMPLETED"
        assert result["result"]["error"] is None and "1 committed" in result["result"]["message"]
    finally:
        owner.close()
    assert len(snapshot(database)["tasks"]) == 1
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT status FROM events WHERE id=?", (event,)).fetchone() == ("COMPLETED",)
        assert connection.execute("SELECT count(*) FROM agent_records WHERE outcome='ROLLED_BACK'").fetchone() == (0,)


def test_cleanup_after_durable_completion_preserves_committed_audit_and_effects(tmp_path):
    database, event, owner, binding = prepared(tmp_path)
    owner.execution.journal(owner.store, "COMPLETED")
    owner.store.finish(event, "COMPLETED")
    transaction, owner.transaction = owner.transaction, None
    transaction.__exit__(None, None, None)
    try:
        result = owner.abort(PlanningStopped("OPERATIONAL_ERROR"))
        assert result["result"]["status"] == "COMPLETED" and result["result"]["error"] is None
    finally:
        owner.close()
    assert len(snapshot(database)["tasks"]) == 1
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT status FROM events").fetchone() == ("COMPLETED",)


def test_confirmed_rollback_is_not_confused_with_commit_ack_failure(tmp_path):
    database, _, owner, binding = prepared(tmp_path)
    owner.transaction = ExitFault(owner.transaction, "rollback")
    try:
        result = owner.complete(binding)
        assert result["result"]["status"] == "RETRY_PENDING"
        assert result["result"]["error"]["code"] == "OPERATIONAL_ERROR"
        assert "0 committed" in result["result"]["message"]
    finally:
        owner.close()
    assert snapshot(database)["tasks"] == []


def test_unreadable_state_after_commit_never_becomes_false_rollback(tmp_path, monkeypatch):
    database, _, owner, binding = prepared(tmp_path)
    def unreadable(*args):
        raise sqlite3.OperationalError("PrivateStateSentinel")
    owner.transaction = ExitFault(owner.transaction, "commit",
        after=lambda: monkeypatch.setattr(owner.store, "state", unreadable))
    try:
        with pytest.raises(sqlite3.Error):
            owner.complete(binding)
    finally:
        with suppress(sqlite3.Error):
            owner.close()
    owner.close()  # Cleanup remains idempotent even when state could not be read.
    assert len(snapshot(database)["tasks"]) == 1
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT status FROM events").fetchone() == ("COMPLETED",)


def test_unconfirmed_transaction_exit_cannot_be_used_as_durable_state(tmp_path):
    database, _, owner, binding = prepared(tmp_path)
    original = owner.transaction
    owner.transaction = ExitFault(original, "leave_open")
    try:
        with pytest.raises(sqlite3.Error, match="closure"):
            owner.complete(binding)
    finally:
        stop = PlanningStopped("OPERATIONAL_ERROR")
        original.__exit__(type(stop), stop, None)
        owner.close()
    assert snapshot(database)["tasks"] == []
