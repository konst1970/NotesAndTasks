"""Real SDK client, subprocess, JSON-RPC handshake and tool contracts (TC-I04)."""

import json
import sqlite3
import sys
from uuid import UUID, uuid4

import pytest

pytest.importorskip("mcp")
import anyio
from jsonschema import Draft202012Validator
from mcp import Client
from mcp.client.stdio import StdioServerParameters


def parameters(database, trace):
    return StdioServerParameters(command=sys.executable, args=[
        "-m", "notesandtasks.mcp_server", "--db", str(database),
        "--timezone", "Europe/Kyiv", "--trace", str(trace)])


def test_stdio_initialization_discovery_and_typed_schemas(tmp_path):
    async def check():
        async with Client(parameters(tmp_path/"mcp.db", tmp_path/"wire.chat.jsonl"),
                          mode="legacy", read_timeout_seconds=10) as client:
            assert client.server_info.name == "NotesAndTasks"
            assert client.protocol_version and client.server_capabilities.tools
            tools = (await client.list_tools()).tools
            assert len(tools) == 24 and len({tool.name for tool in tools}) == 24
            by_name = {tool.name: tool for tool in tools}
            for tool in tools:
                Draft202012Validator.check_schema(tool.input_schema)
                Draft202012Validator.check_schema(tool.output_schema)
                assert tool.description and "Effect:" in tool.description
                assert tool.input_schema["additionalProperties"] is False
                assert tool.annotations.open_world_hint is False
            assert by_name["list_notes"].annotations.read_only_hint is True
            assert by_name["delete_note"].annotations.read_only_hint is False
            assert by_name["create_task"].input_schema["properties"]["priority"]["enum"] == ["LOW", "MEDIUM", "HIGH"]
            assert by_name["create_task"].input_schema["properties"]["priority"]["default"] == "MEDIUM"
            assert by_name["get_note"].input_schema["properties"]["note_id"]["format"] == "uuid"
            assert by_name["set_due_date"].input_schema["properties"]["due_date"]["format"] == "date"
    anyio.run(check)
    records = [json.loads(line) for line in (tmp_path/"wire.chat.jsonl").read_text().splitlines()]
    assert any(row["method"] == "tools/list" and row["request_id"] is not None
               and row["protocol_version"] for row in records)
    assert all(row["configuration"] == "MCP" for row in records)
    assert all(UUID(row["correlation_id"]) for row in records)


def test_actual_calls_structured_errors_audit_and_private_protocol_trace(tmp_path):
    database, trace = tmp_path/"mcp.db", tmp_path/"wire.chat.jsonl"
    correlation = str(uuid4())
    async def check():
        async with Client(parameters(database, trace), mode="legacy", read_timeout_seconds=10) as client:
            listed = {tool.name: tool for tool in (await client.list_tools()).tools}
            meta = {"notesandtasks/correlation_id": correlation}
            created = await client.call_tool("create_note", {"title": "PrivateTitleSentinel", "content": "PrivateBodySentinel"}, meta=meta)
            assert created.is_error is False
            outcome = created.structured_content
            Draft202012Validator(listed["create_note"].output_schema).validate(outcome)
            assert json.loads(created.content[0].text) == outcome
            note_id = outcome["result"]["id"]
            assert UUID(note_id) and outcome["ok"] is True
            assert (await client.call_tool("get_note", {"note_id": note_id}, meta=meta)).structured_content == outcome
            for name, arguments, code in [
                ("unknown", {}, "UNKNOWN_TOOL"),
                ("create_note", {"title": " "}, "INVALID_ARGUMENT"),
                ("get_note", {"note_id": str(uuid4())}, "NOT_FOUND"),
                ("create_task", {"title": "Invalid", "priority": "URGENT"}, "INVALID_ARGUMENT"),
                ("create_note", {"title": "Extra", "configuration": "AGENT"}, "INVALID_ARGUMENT"),
                ("create_task", {"title": "Invalid date", "due_date": "2026-02-30"}, "INVALID_ARGUMENT"),
            ]:
                error = await client.call_tool(name, arguments, meta=meta)
                assert error.is_error and error.structured_content["error"]["code"] == code
                assert error.structured_content["ok"] is False
                assert json.loads(error.content[0].text) == error.structured_content
            denied = await client.call_tool("create_note", {"title": "No mutation"},
                meta={"notesandtasks/correlation_id": "not-a-uuid"})
            assert denied.is_error and denied.structured_content["error"]["code"] == "INVALID_ARGUMENT"
            default = await client.call_tool("create_task", {"title": "Defaults"})
            task = default.structured_content["result"]
            assert (task["status"], task["priority"], task["due_date"], task["note_id"]) == ("TODO", "MEDIUM", None, None)
    anyio.run(check)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT title FROM notes").fetchall() == [("PrivateTitleSentinel",)]
        rows = connection.execute("SELECT configuration,correlation_id,operation,outcome FROM audit_records").fetchall()
        assert rows[:3] == [("MCP",correlation,"create_note","SUCCESS"), ("MCP",correlation,"get_note","SUCCESS"),
                            ("MCP",correlation,"create_note","FAILURE")]
        assert all(row[0] == "MCP" and UUID(row[1]) for row in rows)
        assert connection.execute("SELECT count(*) FROM events").fetchone() == (1,)
    text = trace.read_text()
    assert "PrivateTitleSentinel" not in text and "PrivateBodySentinel" not in text and "not-a-uuid" not in text
    records = [json.loads(line) for line in text.splitlines()]
    assert any(row["kind"] == "protocol_result" and row["method"] == "tools/call" and row["tool"] == "create_note"
               and row["correlation_id"] == correlation and row["outcome"] == "SUCCESS"
               and row["request_id"] is not None for row in records)
