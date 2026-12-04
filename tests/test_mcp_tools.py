"""Synchronous host boundary backed by the actual asynchronous SDK/stdio client."""

import importlib
import json
import sqlite3
from uuid import uuid4

import pytest
pytest.importorskip("mcp")

from notesandtasks.audit import OperationContext
from notesandtasks.direct_tools import ToolInputError
from tests.test_mcp_server import parameters


def gateway(database, trace, **options):
    module = importlib.import_module("notesandtasks.mcp_tools")
    return module.MCPTools(parameters(database, trace), **options)


def test_gateway_discovers_prepares_calls_and_closes_real_transport(tmp_path):
    database, trace = tmp_path/"mcp.db", tmp_path/"wire.chat.jsonl"
    correlation = uuid4()
    with gateway(database, trace) as tools:
        assert tools.server_info.name == "NotesAndTasks" and tools.protocol_version
        schemas = tools.schemas()
        assert len(schemas) == 24
        schemas[0]["function"]["parameters"]["properties"].clear()
        assert tools.schemas()[0]["function"]["parameters"]["properties"]
        assert tools.is_mutating("create_note") and not tools.is_mutating("get_note")
        tools.prepare("create_note", {"title": "Synthetic"})
        with sqlite3.connect(database) as connection:
            assert connection.execute("SELECT count(*) FROM notes").fetchone() == (0,)
        created = tools.execute("create_note", {"title": "Synthetic"},
            context=OperationContext(configuration="MCP", correlation_id=correlation))
        assert created["ok"] and created["result"]["title"] == "Synthetic"
        assert tools.execute("get_note", {"note_id": created["result"]["id"]}) == created
    assert tools.execute("list_notes", {})["error"]["code"] == "MCP_UNAVAILABLE"
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT configuration,correlation_id FROM audit_records WHERE operation='create_note'").fetchone() == ("MCP",str(correlation))
    rows = [json.loads(line) for line in trace.read_text().splitlines()]
    assert sum(row["kind"] == "protocol_request" for row in rows) == 2


@pytest.mark.parametrize("name,arguments", [
    ("unknown", {}), ("create_note", {}), ("create_note", {"title": True}),
    ("list_notes", {"include_archived": "yes"}), ("get_note", {"note_id": "bad"}),
    ("create_task", {"title": "Synthetic", "priority": "URGENT"}),
    ("create_task", {"title": "Synthetic", "due_date": "2026-02-30"}),
    ("create_note", {"title": "Synthetic", "configuration": "AGENT"}),
    ("create_note", "not an object"),
])
def test_gateway_preflight_rejects_wire_errors_without_protocol_calls(tmp_path, name, arguments):
    trace = tmp_path/"wire.chat.jsonl"
    with gateway(tmp_path/"mcp.db", trace) as tools:
        with pytest.raises(ToolInputError):
            tools.prepare(name, arguments)
        result = tools.execute(name, arguments)
        assert result["ok"] is False and result["error"]["code"] in ("UNKNOWN_TOOL", "INVALID_ARGUMENT")
    assert not any(json.loads(line)["kind"] == "protocol_request" for line in trace.read_text().splitlines())
