"""Trusted final reports preserve actual server outcomes after domain rejection."""

from copy import deepcopy
import sqlite3

import pytest
pytest.importorskip("mcp")

from tests.test_mcp_agent_recovery import normal
from tests.test_mcp_agent_server import seed
from tests.test_tasks import snapshot


def test_report_returns_actual_rollback_and_cannot_finalize_an_active_event(tmp_path):
    """TC-A08/TC-I09: a rejected call's final report is server-owned evidence."""
    database = tmp_path / "synthetic.sqlite3"
    note, event = seed(database)
    before = snapshot(database)
    with normal(database, tmp_path / "wire.chat.jsonl") as remote:
        binding = deepcopy(remote.control("begin", event_id=event)["result"]["session"])
        assert remote.control("report")["error"]["code"] == "INVALID_SESSION"
        assert remote.execute("create_task", {"title": "Submit the article", "note_id": note})["ok"]
        assert remote.execute("delete_note", {"note_id": note})["error"]["code"] == "POLICY_DENIED"
        report = remote.control("report")
        assert report["ok"] and report["result"]["status"] == "SKIPPED"
        result = report["result"]
        assert result["event_id"] == event and result["attempts"] == 1
        assert result["correlation_id"] == binding["correlation_id"]
        assert result["error"]["code"] == "POLICY_DENIED" and "0 committed" in result["message"]
        assert next(row for row in result["results"] if row["tool"] == "create_task")["outcome"]["error"]["code"] == "ROLLED_BACK"
        assert remote.control("complete", session=binding)["error"]["code"] == "INVALID_SESSION"
    assert snapshot(database) == before


@pytest.mark.parametrize("field,value", [("token", "foreign"), ("attempt", True), ("extra", "ALLOW")])
def test_report_rejects_foreign_or_malformed_closed_binding(tmp_path, field, value):
    database = tmp_path / "synthetic.sqlite3"
    _, event = seed(database)
    with normal(database, tmp_path / "wire.chat.jsonl") as remote:
        binding = deepcopy(remote.control("begin", event_id=event)["result"]["session"])
        done = remote.control("abort", error_code="PROVIDER_ERROR")
        assert done["result"]["status"] == "RETRY_PENDING"
        rejected = remote.control("report", session={**binding, field: value})
        assert rejected["error"]["code"] == "INVALID_SESSION"
        assert remote.control("report", session=binding) == done


def test_report_is_read_only_and_old_attempt_cannot_read_a_new_attempt_report(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    _, event = seed(database)
    with normal(database, tmp_path / "wire.chat.jsonl") as remote:
        first = deepcopy(remote.control("begin", event_id=event)["result"]["session"])
        done = remote.control("abort", error_code="PROVIDER_ERROR")
        with sqlite3.connect(database) as connection:
            count = connection.execute("SELECT count(*) FROM agent_records").fetchone()
        assert remote.control("report", session=first) == done
        assert remote.control("report", session=first) == done
        with sqlite3.connect(database) as connection:
            assert connection.execute("SELECT count(*) FROM agent_records").fetchone() == count
        second = deepcopy(remote.control("begin", event_id=event)["result"]["session"])
        remote.control("abort", error_code="PROVIDER_ERROR")
        assert remote.control("report", session=first)["error"]["code"] == "INVALID_SESSION"
        assert remote.control("report", session=second)["result"]["attempts"] == 2
