"""Lost replies, fail-closed storage, startup and local transport boundaries."""

import importlib
import json
import sqlite3
import sys

import pytest
pytest.importorskip("mcp")
from mcp.client.stdio import StdioServerParameters

from tests.test_chatbot import Scripted, assistant, call
from tests.test_mcp_tools import gateway
from tests.test_tasks import snapshot


@pytest.mark.parametrize("mode", ["disconnect", "timeout", "malformed", "inconsistent"])
def test_committed_write_with_unusable_reply_is_unknown_and_never_replayed(tmp_path, mode):
    module = importlib.import_module("notesandtasks.mcp_tools")
    from notesandtasks.mcp_host import MCPHost
    database = tmp_path/"mcp.db"
    peer = StdioServerParameters(command=sys.executable, args=["-m", "tests.mcp_fault_server", mode, str(database)])
    with module.MCPTools(peer) as tools:
        provider = Scripted(assistant(call("create_note", title="Committed once")))
        host = MCPHost(provider, tools, trace_path=tmp_path/"host.chat.jsonl")
        pending = host.ask("Create one synthetic note")
        assert pending.status == "approval_required" and snapshot(database)["notes"] == []
        tools.timeout = 0.2
        reply = host.confirm(pending.proposal_id, approved=True)
        assert reply.status == "error"
        assert reply.results[0]["outcome"]["error"]["code"] == "OUTCOME_UNKNOWN"
        assert "unknown" in reply.message.lower() and "1 failed" not in reply.message
        assert len(snapshot(database)["notes"]) == 1
        assert host.confirm(pending.proposal_id, approved=True).status == "error"
        assert tools.execute("create_note", {"title": "Do not replay"})["error"]["code"] == "MCP_UNAVAILABLE"
        assert len(snapshot(database)["notes"]) == 1 and len(provider.requests) == 1
    rows = [json.loads(line) for line in (tmp_path/"host.chat.jsonl").read_text().splitlines()]
    assert any(row["kind"] == "tool_result" and row["outcome"] == "UNKNOWN" for row in rows)


def test_audit_storage_failure_is_explicit_and_rolls_back(tmp_path):
    database = tmp_path/"mcp.db"
    with gateway(database, tmp_path/"wire.chat.jsonl") as tools:
        with sqlite3.connect(database) as connection:
            connection.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON audit_records BEGIN SELECT RAISE(ABORT, 'PrivateStorageSentinel'); END")
        before = snapshot(database)
        reply = tools.execute("create_note", {"title": "Must roll back"})
        assert reply["ok"] is False and reply["error"]["code"] == "AUDIT_ERROR"
        assert "PrivateStorageSentinel" not in str(reply)
        assert snapshot(database) == before


def test_failed_startup_is_sanitized_and_closes_transport(tmp_path):
    module = importlib.import_module("notesandtasks.mcp_tools")
    peer = StdioServerParameters(command=sys.executable, args=["-c", "raise SystemExit(7)"])
    with pytest.raises(module.MCPConnectionError, match="initialization failed"):
        with module.MCPTools(peer):
            pytest.fail("Startup must fail")


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), True, "10"])
def test_gateway_timeout_must_be_positive_finite_number(timeout, tmp_path):
    with pytest.raises(ValueError):
        gateway(tmp_path/"mcp.db", tmp_path/"wire.chat.jsonl", timeout=timeout)


def test_gateway_rejects_network_transport():
    module = importlib.import_module("notesandtasks.mcp_tools")
    with pytest.raises(ValueError, match="local stdio"):
        module.MCPTools("https://example.com/mcp")
