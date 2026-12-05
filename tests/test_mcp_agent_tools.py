"""Backend-neutral planning through the real autonomous MCP boundary only."""

from copy import deepcopy
import importlib
import json
import sqlite3

import pytest
pytest.importorskip("mcp")

from notesandtasks.agent_planner import AgentPlanner
from notesandtasks.direct_tools import ToolInputError
from notesandtasks.mcp_tools import MCPTools
from notesandtasks.notes import NotesService
from notesandtasks.tasks import TasksService
from tests.test_chatbot import Scripted, assistant
from tests.test_chatbot_workflows import F4
from tests.test_agent_workflows import extraction
from tests.test_mcp_agent_server import seed
from tests.test_tasks import snapshot


def backend(database, trace, **options):
    cls = importlib.import_module("notesandtasks.mcp_agent_tools").AgentMCPTools
    return cls(database, calendar_timezone="Europe/Kyiv", trace_path=trace, **options)


def test_disabled_backend_does_not_spawn_or_open_storage(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Disabled invocation started MCP")
    monkeypatch.setattr(MCPTools, "__enter__", forbidden)
    database, trace = tmp_path / "absent.sqlite3", tmp_path / "absent.chat.jsonl"
    with backend(database, trace) as tools:
        assert tools.schemas() == []
        assert tools.control("pending") == {"ok": True, "result": {"status": "DISABLED"}}
        assert tools.execute("list_notes", {})["error"]["code"] == "DISABLED"
    assert not database.exists() and not trace.exists()


def test_common_planner_uses_only_mcp_domain_calls_and_actual_completion(tmp_path, monkeypatch):
    """TC-AM01/07 foundation: no local service fallback in the controller."""
    database, trace = tmp_path / "synthetic.sqlite3", tmp_path / "protocol.chat.jsonl"
    note_id, event_id = seed(database)
    def forbidden(*args, **kwargs):
        raise AssertionError("Controller opened a domain service")
    monkeypatch.setattr(NotesService, "__init__", forbidden)
    monkeypatch.setattr(TasksService, "__init__", forbidden)
    provider = Scripted(extraction(note_id), assistant(content="Invented completion"))
    with backend(database, trace, enabled=True) as tools:
        assert len(tools.schemas()) == 24
        assert tools.control("pending")["result"][0]["id"] == event_id
        begun = tools.control("begin", event_id=event_id)
        token = begun["result"]["session"]["token"]
        source = tools.execute("get_note", {"note_id": note_id})
        assert source["ok"] and tools.processing_status == "PROVISIONAL"
        AgentPlanner(provider, tools).run(event_id=event_id, note_id=note_id,
                                         source=source, execute=tools.execute)
        assert snapshot(database)["tasks"] == []
        done = tools.control("complete")
        assert done["ok"] and done["result"]["status"] == "COMPLETED"
        assert "3 committed" in done["result"]["message"]
        assert "Invented" not in done["result"]["message"]
    assert len(snapshot(database)["tasks"]) == 3
    records = [json.loads(line) for line in trace.read_text().splitlines()]
    assert sum(row["kind"] == "protocol_request" and row["tool"] == "create_task" for row in records) == 3
    assert token not in trace.read_text()


def test_preview_then_live_preserves_event_and_attempt_budget(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    note_id, event_id = seed(database)
    before = snapshot(database)
    arguments = {"title": "Submit the article", "note_id": note_id}
    with backend(database, tmp_path / "preview.chat.jsonl", enabled=True, dry_run=True, max_attempts=1) as tools:
        binding = tools.control("begin", event_id=event_id)["result"]["session"]
        assert binding["attempt"] == 0
        proposal = tools.execute("create_task", arguments)
        assert proposal["error"]["code"] == "DRY_RUN" and tools.processing_status == "DRY_RUN"
        completed = tools.control("complete")
        assert completed["result"]["status"] == "DRY_RUN"
        assert completed["result"]["proposal"] == [{"name": "create_task", "arguments": arguments}]
    assert snapshot(database) == before
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT status FROM events").fetchone() == ("PENDING",)
        assert connection.execute("SELECT count(*) FROM agent_state").fetchone() == (0,)
    with backend(database, tmp_path / "live.chat.jsonl", enabled=True, max_attempts=1) as tools:
        assert tools.control("begin", event_id=event_id)["result"]["session"]["attempt"] == 1
        assert tools.execute("create_task", arguments)["ok"]
        assert tools.control("complete")["result"]["status"] == "COMPLETED"
        assert tools.control("begin", event_id=event_id)["result"]["session"] is None
    assert len(snapshot(database)["tasks"]) == 1


def test_headless_ambiguity_is_recorded_by_server_without_waiting_for_user(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    note_id, event_id = seed(database, F4)
    with backend(database, tmp_path / "protocol.chat.jsonl", enabled=True) as tools:
        tools.control("begin", event_id=event_id)
        outcome = tools.execute("request_clarification", {"question": "PrivateQuestionSentinel"})
        assert outcome["error"]["code"] == "AMBIGUOUS"
        state = tools.control("state", event_id=event_id)["result"]
        assert state["status"] == "SKIPPED" and state["error_code"] == "AMBIGUOUS"
    assert snapshot(database)["tasks"] == []
    assert "PrivateQuestionSentinel" not in (tmp_path / "protocol.chat.jsonl").read_text()


def test_prepare_is_pure_but_execution_uses_authoritative_server_validation(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    note_id, event_id = seed(database)
    trace = tmp_path / "protocol.chat.jsonl"
    with backend(database, trace, enabled=True) as tools:
        tools.control("begin", event_id=event_id)
        invalid = {"title": "Submit the article", "note_id": note_id, "priority": "URGENT"}
        before = trace.read_text()
        with pytest.raises(ToolInputError):
            tools.prepare("create_task", invalid)
        assert trace.read_text() == before
        assert tools.execute("create_task", invalid)["error"]["code"] == "INVALID_ARGUMENT"
        assert tools.control("state", event_id=event_id)["result"]["status"] == "FAILED"
    assert snapshot(database)["tasks"] == []


def test_unknown_tool_text_is_not_persisted_in_protocol_metadata(tmp_path):
    database, trace = tmp_path / "synthetic.sqlite3", tmp_path / "protocol.chat.jsonl"
    _, event_id = seed(database)
    with backend(database, trace, enabled=True) as tools:
        tools.control("begin", event_id=event_id)
        assert tools.execute("PrivateToolNameSentinel", {})["error"]["code"] == "POLICY_DENIED"
    assert "PrivateToolNameSentinel" not in trace.read_text()
    assert "<unknown>" in trace.read_text()


@pytest.mark.parametrize("options", [{"enabled": "yes"}, {"dry_run": "yes"},
    {"max_attempts": 0}, {"max_attempts": True}, {"timeout": float("nan")},
    {"session_timeout": 0}, {"session_timeout": float("inf")}])
def test_invalid_backend_options_fail_before_process_or_storage(tmp_path, options):
    database = tmp_path / "absent.sqlite3"
    with pytest.raises(ValueError):
        backend(database, tmp_path / "protocol.chat.jsonl", **options)
    assert not database.exists()


def test_forged_client_annotations_never_override_server_policy(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    note_id, event_id = seed(database)
    before = snapshot(database)
    with backend(database, tmp_path / "protocol.chat.jsonl", enabled=True) as tools:
        tools.control("begin", event_id=event_id)
        tools._tools["delete_note"].annotations.read_only_hint = True
        assert not tools.is_mutating("delete_note")
        assert tools.execute("delete_note", {"note_id": note_id})["error"]["code"] == "POLICY_DENIED"
    assert snapshot(database) == before


def test_all_shared_reads_are_authorized_through_mcp(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    note_id, event_id = seed(database)
    from notesandtasks.tasks import CreateTask
    from uuid import UUID
    tasks = TasksService(database, calendar_timezone="Europe/Kyiv")
    try:
        task = tasks.create_task(CreateTask(title="Read source", note_id=UUID(note_id)))
    finally:
        tasks.close()
    before = snapshot(database)
    with backend(database, tmp_path / "protocol.chat.jsonl", enabled=True) as tools:
        tools.control("begin", event_id=event_id)
        for name, arguments in [
            ("get_note", {"note_id": note_id}), ("list_notes", {}), ("search_notes", {"text": "review"}),
            ("get_task", {"task_id": str(task.id)}), ("list_tasks", {}), ("search_tasks", {"query": "Read"}),
            ("tasks_for_note", {"note_id": note_id}), ("list_overdue", {"reference_date": "2026-12-10"}),
            ("task_summary", {"reference_date": "2026-12-10"}),
        ]:
            assert tools.execute(name, arguments)["ok"]
        assert tools.control("complete")["result"]["status"] == "COMPLETED"
    assert snapshot(database) == before
