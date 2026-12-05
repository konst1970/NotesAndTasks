"""Lost replies resolve only after closing/fencing and authoritative MCP state."""

import json
import sqlite3
import sys
from uuid import uuid4

import pytest
pytest.importorskip("mcp")
from mcp.client.stdio import StdioServerParameters

from notesandtasks.agent import Agent
from notesandtasks.mcp_agent_tools import AgentMCPTools
from tests.test_mcp_agent_server import seed
from tests.test_tasks import snapshot


def fault_tools(database, trace, marker, mode, **options):
    tools = AgentMCPTools(database, calendar_timezone="Europe/Kyiv", enabled=True,
                         trace_path=trace, **options)
    tools.parameters = StdioServerParameters(command=sys.executable, args=[
        "-m", "tests.mcp_agent_fault_server", mode, str(marker), *tools.parameters.args[2:]])
    return tools


@pytest.mark.parametrize("mode", [
    "domain_disconnect", "domain_timeout", "domain_malformed", "domain_inconsistent", "domain_foreign",
    "begin_disconnect", "begin_malformed", "begin_foreign",
    "complete_disconnect", "complete_timeout", "complete_malformed", "complete_foreign",
    "abort_disconnect", "abort_malformed",
])
def test_uncertain_reply_is_never_replayed_and_is_resolved_by_fenced_state(tmp_path, mode):
    """TC-AM05/06: faults occur after real SQLite effects or durable completion."""
    database, trace, marker = tmp_path / "synthetic.sqlite3", tmp_path / "wire.chat.jsonl", tmp_path / "peer.jsonl"
    note, event = seed(database)
    before = snapshot(database)
    with fault_tools(database, trace, marker, mode) as remote:
        remote.timeout = 0.2
        begun = remote.control("begin", event_id=event)
        if mode.startswith("begin_"):
            uncertain = begun
        else:
            assert begun["ok"]
            result = remote.execute("create_task", {"title": "Submit the article", "note_id": note})
            if mode.startswith("domain_"):
                uncertain = result
            elif mode.startswith("complete_"):
                assert result["ok"]
                uncertain = remote.control("complete")
            else:
                assert result["ok"]
                uncertain = remote.control("abort", error_code="PROVIDER_ERROR")
        assert not uncertain["ok"] and uncertain["error"]["code"] == "OUTCOME_UNKNOWN"
        assert remote.execute("create_task", {"title": "Do not replay", "note_id": note})["error"]["code"] == "MCP_UNAVAILABLE"
        resolution = remote.reconcile()
        assert resolution["ok"], resolution
        assert resolution["result"]["event"]["id"] == event
        assert resolution["result"]["event"]["attempts"] == 1
        if mode.startswith("complete_"):
            assert resolution["result"]["status"] == "COMPLETED"
            assert resolution["result"]["domain_effects_committed"] is True
            assert resolution["result"]["retry_allowed"] is False
        else:
            assert resolution["result"]["status"] == "ROLLED_BACK"
            assert resolution["result"]["domain_effects_committed"] is False
            assert resolution["result"]["retry_allowed"] is True
        assert remote.execute("create_task", {"title": "Still do not replay", "note_id": note})["error"]["code"] == "MCP_UNAVAILABLE"
    expected = 1 if mode.startswith("complete_") else 0
    after = snapshot(database)
    assert after["notes"] == before["notes"] and len(after["tasks"]) == expected
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT attempts FROM agent_state").fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM audit_records WHERE operation='create_task' AND outcome='SUCCESS'").fetchone() == (expected,)
    actions = [json.loads(line)["phase"] for line in marker.read_text().splitlines()]
    assert actions.count("task_provisional") == (0 if mode.startswith("begin_") else 1)


def test_failed_close_cannot_claim_reconciliation_or_start_an_inspector(tmp_path, monkeypatch):
    database = tmp_path / "synthetic.sqlite3"
    note, event = seed(database)
    with fault_tools(database, tmp_path / "wire.chat.jsonl", tmp_path / "peer.jsonl", "domain_malformed") as remote:
        remote.control("begin", event_id=event)
        assert remote.execute("create_task", {"title": "Submit the article", "note_id": note})["error"]["code"] == "OUTCOME_UNKNOWN"
        with monkeypatch.context() as patch:
            def unavailable(*args, **kwargs):
                raise RuntimeError("PrivateCloseSentinel")
            def forbidden(*args, **kwargs):
                raise AssertionError("Inspector started before old session was closed")
            patch.setattr(remote, "close", unavailable)
            patch.setattr(AgentMCPTools, "__enter__", forbidden)
            result = remote.reconcile()
            assert result["error"]["code"] == "OUTCOME_UNKNOWN"
            assert "PrivateCloseSentinel" not in str(result)


def test_another_worker_prevents_authoritative_reconciliation_until_fenced(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    note, event = seed(database)
    with fault_tools(database, tmp_path / "wire.chat.jsonl", tmp_path / "peer.jsonl", "domain_disconnect") as remote:
        remote.control("begin", event_id=event)
        assert remote.execute("create_task", {"title": "Submit the article", "note_id": note})["error"]["code"] == "OUTCOME_UNKNOWN"
        remote.close()
        with Agent(database, calendar_timezone="Europe/Kyiv", provider=None, enabled=True):
            assert remote.reconcile()["error"]["code"] == "OUTCOME_UNKNOWN"
        assert remote.reconcile()["result"]["status"] == "ROLLED_BACK"
    assert snapshot(database)["tasks"] == []


def test_missing_storage_is_unknown_and_reconciliation_does_not_create_replacement(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    note, event = seed(database)
    with fault_tools(database, tmp_path / "wire.chat.jsonl", tmp_path / "peer.jsonl", "domain_disconnect") as remote:
        remote.control("begin", event_id=event)
        assert remote.execute("create_task", {"title": "Submit the article", "note_id": note})["error"]["code"] == "OUTCOME_UNKNOWN"
        remote.close()
        backup = database.with_name("preserved.sqlite3")
        database.rename(backup)
        try:
            assert remote.reconcile()["error"]["code"] == "OUTCOME_UNKNOWN"
            assert not database.exists()
        finally:
            backup.rename(database)


def test_uncertain_event_identity_cannot_be_replaced_by_an_unrelated_uuid(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    note, event = seed(database)
    with fault_tools(database, tmp_path / "wire.chat.jsonl", tmp_path / "peer.jsonl", "domain_disconnect") as remote:
        remote.control("begin", event_id=event)
        assert remote.execute("create_task", {"title": "Submit the article", "note_id": note})["error"]["code"] == "OUTCOME_UNKNOWN"
        assert remote.reconcile(str(uuid4()))["error"]["code"] == "INVALID_ARGUMENT"
        assert remote.reconcile("invalid")["error"]["code"] == "INVALID_ARGUMENT"
        assert remote.reconcile()["result"]["event"]["id"] == event


def test_disabled_reconciliation_does_not_start_transport_or_storage(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Disabled reconciliation started MCP")
    monkeypatch.setattr(AgentMCPTools, "__enter__", forbidden)
    remote = AgentMCPTools(tmp_path / "absent.sqlite3", calendar_timezone="Europe/Kyiv")
    assert remote.reconcile()["result"]["status"] == "DISABLED"
    assert not (tmp_path / "absent.sqlite3").exists()


def test_reconciliation_trace_links_authoritative_state_and_clears_untrusted_marker(tmp_path):
    database, trace = tmp_path / "synthetic.sqlite3", tmp_path / "wire.chat.jsonl"
    note, event = seed(database)
    with fault_tools(database, trace, tmp_path / "peer.jsonl", "domain_foreign") as remote:
        token = remote.control("begin", event_id=event)["result"]["session"]["token"]
        assert remote.execute("create_task", {"title": "Submit the article", "note_id": note})["error"]["code"] == "OUTCOME_UNKNOWN"
        assert remote.processing_status is None
        resolution = remote.reconcile()
        authoritative = resolution["result"]["event"]
    records = [json.loads(line) for line in trace.read_text().splitlines()]
    assert any(row.get("kind") == "control_result" and row.get("action") == "state"
               and row.get("event_id") == event and row.get("attempt") == 1
               and row.get("correlation_id") == authoritative["correlation_id"] for row in records)
    assert token not in trace.read_text() and "Submit the article" not in trace.read_text()
