"""Session deadlines are enforced at authorization, independent of watchdog timing."""

import sqlite3
import time

import pytest

from notesandtasks.agent_session import EventSession
from tests.test_mcp_agent_server import seed
from tests.test_tasks import snapshot


@pytest.mark.parametrize("operation", ["domain", "complete"])
def test_expired_binding_cannot_execute_or_commit_between_watchdog_ticks(tmp_path, operation):
    """TC-AM02/04 foundation: elapsed lifetime must invalidate authorization itself."""
    database = tmp_path / "synthetic.sqlite3"
    note_id, event_id = seed(database)
    with EventSession(database, calendar_timezone="Europe/Kyiv") as owner:
        binding = owner.begin(event_id)["result"]["session"]
        arguments = {"title": "Submit the article", "note_id": note_id}
        if operation == "complete":
            assert owner.call("create_task", arguments, binding)["ok"]
        owner.touched = time.monotonic() - 301
        result = owner.call("create_task", arguments, binding) if operation == "domain" else owner.complete(binding)
        assert result["ok"] is False and result["error"]["code"] == "INVALID_SESSION"
    assert snapshot(database)["tasks"] == []
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT status FROM events").fetchone() == ("PENDING",)
        assert connection.execute("SELECT attempts FROM agent_state").fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM audit_records WHERE operation='create_task' AND outcome='SUCCESS'").fetchone() == (0,)


@pytest.mark.parametrize("timeout", [0, -1, True, float("nan"), float("inf")])
def test_invalid_owner_deadline_is_rejected_before_database_or_lock(tmp_path, timeout):
    database = tmp_path / "absent.sqlite3"
    with pytest.raises(ValueError):
        EventSession(database, calendar_timezone="Europe/Kyiv", session_timeout=timeout)
    assert not database.exists() and not database.with_name(database.name + ".agent.lock").exists()
