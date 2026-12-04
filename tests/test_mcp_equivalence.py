"""All 24 operations through actual MCP versus independent core snapshots."""

import importlib
import sqlite3
from uuid import UUID

import pytest
pytest.importorskip("mcp")
import anyio
from mcp import Client

from tests.test_mcp_server import parameters
from tests.test_mcp_tools import gateway
from tests.test_chatbot import Scripted, assistant, call
from tests.test_chatbot_equivalence import IDS, cases
from tests.test_tasks import api, clock, database, service, f1, f2, snapshot
from tests.test_cli_equivalence import plain, normalized_result, normalized_state


@pytest.mark.parametrize("index", range(24), ids=["TC-COV-MCP-"+value for value in IDS])
@pytest.mark.parametrize("adapter", ["protocol", "host"])
def test_protocol_matches_core_results_and_state(database, tmp_path, api, clock, f1, f2, index, adapter):
    reference = tmp_path/"reference.db"
    with sqlite3.connect(database) as source, sqlite3.connect(reference) as target:
        source.backup(target)
    notes_api = importlib.import_module("notesandtasks.notes")
    notes = notes_api.NotesService(reference, clock=clock)
    tasks = api.TasksService(reference, calendar_timezone="Europe/Kyiv", clock=clock)
    name, arguments, direct = cases(notes,tasks,api,notes_api,f1,f2)[index]
    try:
        expected = plain(direct())
    finally:
        notes.close()
        tasks.close()
    async def check():
        async with Client(parameters(database,tmp_path/"wire.chat.jsonl"), mode="legacy", read_timeout_seconds=10) as client:
            await client.list_tools()
            reply = await client.call_tool(name,arguments)
            assert reply.is_error is False
            return reply.structured_content
    if adapter == "protocol":
        actual = anyio.run(check)
    else:
        from notesandtasks.mcp_host import MCPHost
        with gateway(database,tmp_path/"wire.chat.jsonl") as tools:
            host = MCPHost(Scripted(assistant(call(name,**arguments)),assistant()), tools,
                           trace_path=tmp_path/"host.chat.jsonl")
            before = snapshot(database)
            reply = host.ask("Perform the synthetic operation")
            if reply.status == "approval_required":
                assert snapshot(database) == before
                reply = host.confirm(reply.proposal_id,approved=True)
            assert reply.status == "complete"
            actual = reply.results[-1]["outcome"]
    ids = {str(value) for value in (*f1,*f2)}
    assert actual["ok"] is True
    assert normalized_result(actual["result"],ids) == normalized_result(expected,ids)
    assert normalized_state(snapshot(database),ids) == normalized_state(snapshot(reference),ids)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT configuration,operation,outcome FROM audit_records").fetchall() == [("MCP",name,"SUCCESS")]


@pytest.mark.parametrize("index", range(24), ids=["TC-COV-MCP-"+value+"-negative" for value in IDS])
@pytest.mark.parametrize("adapter", ["protocol", "host"])
def test_invalid_protocol_calls_are_explicit_and_atomic(database, tmp_path, f1, f2, index, adapter):
    n,t,unknown=str(f1[0]),str(f2[0]),str(UUID(int=999))
    invalid=[
        ("create_note",{"title":" "}), ("update_note",{"note_id":n,"title":" "}),
        ("delete_note",{"note_id":unknown}), ("get_note",{"note_id":unknown}),
        ("list_notes",{"include_archived":"yes"}), ("search_notes",{}),
        ("add_tag",{"note_id":n,"tag":" "}), ("remove_tag",{"note_id":n,"tag":" "}),
        ("archive_note",{"note_id":unknown}), ("restore_note",{"note_id":unknown}),
        ("create_task",{"title":" "}), ("update_task",{"task_id":t,"title":" "}),
        ("delete_task",{"task_id":unknown}), ("get_task",{"task_id":unknown}),
        ("list_tasks",{"due_from":"2026-12-11","due_to":"2026-12-09"}), ("search_tasks",{}),
        ("set_priority",{"task_id":t,"priority":"URGENT"}), ("set_due_date",{"task_id":t,"due_date":"2026-02-30"}),
        ("set_status",{"task_id":t,"status":"BLOCKED"}), ("list_overdue",{"reference_date":"invalid"}),
        ("link_task",{"task_id":t,"note_id":unknown}), ("unlink_task",{"task_id":unknown}),
        ("tasks_for_note",{"note_id":unknown}), ("task_summary",{"reference_date":"invalid"}),
    ]
    name, arguments = invalid[index]
    before = snapshot(database)
    async def check():
        async with Client(parameters(database,tmp_path/"wire.chat.jsonl"), mode="legacy", read_timeout_seconds=10) as client:
            await client.list_tools()
            reply = await client.call_tool(name,arguments)
            assert reply.is_error is True and reply.structured_content["ok"] is False
            assert reply.structured_content["error"]["code"] in ("INVALID_ARGUMENT", "NOT_FOUND")
            assert reply.structured_content["error"]["message"]
    if adapter == "protocol":
        anyio.run(check)
    else:
        from notesandtasks.mcp_host import MCPHost
        with gateway(database,tmp_path/"wire.chat.jsonl") as tools:
            host = MCPHost(Scripted(assistant(call(name,**arguments))),tools,trace_path=tmp_path/"host.chat.jsonl")
            reply = host.ask("Perform the synthetic invalid operation")
            if reply.status == "approval_required":
                assert snapshot(database) == before
                reply = host.confirm(reply.proposal_id,approved=True)
            assert reply.status == "error"
            if reply.error:
                assert reply.error["code"] == "INVALID_TOOL_CALL"
            else:
                assert reply.results[-1]["outcome"]["error"]["code"] in ("INVALID_ARGUMENT", "NOT_FOUND")
    assert snapshot(database) == before
