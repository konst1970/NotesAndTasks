"""Actual headless A6 CLI, loopback provider double and optional dependency isolation."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

from notesandtasks.agent import Agent
from tests.test_agent_terminal import seed
from tests.test_agent_workflows import extraction
from tests.test_chatbot import Scripted, assistant, call
from tests.test_chatbot_terminal import server
from tests.test_tasks import snapshot


def command(database, *options):
    return [sys.executable, "-m", "notesandtasks.mcp_agent", "--db", str(database),
            "--timezone", "Europe/Kyiv", *options]


def execute(database, *options, **kwargs):
    environment = {key: value for key, value in os.environ.items() if key not in ("DISPLAY", "WAYLAND_DISPLAY")}
    return subprocess.run(command(database, *options), input="Ignored stdin; there is no human session.\n",
        capture_output=True, text=True, timeout=25, env=environment, **kwargs)


def test_help_documents_enablement_provider_and_separate_protocol_limits():
    result = subprocess.run([sys.executable, "-m", "notesandtasks.mcp_agent", "--help"],
        capture_output=True, text=True, timeout=15)
    assert result.returncode == 0 and result.stderr == ""
    for option in ("--db", "--timezone", "--enable", "--dry-run", "--max-attempts", "--max-steps",
                   "--event-id", "--model", "--base-url", "--timeout", "--mcp-timeout", "--session-timeout", "--protocol-trace", "--json"):
        assert option in result.stdout


def test_disabled_cli_does_not_construct_provider_or_touch_paths(tmp_path, monkeypatch, capsys):
    module = importlib.import_module("notesandtasks.mcp_agent")
    def forbidden(*args, **kwargs):
        raise AssertionError("Disabled CLI constructed a provider")
    monkeypatch.setattr("notesandtasks.providers.OllamaProvider", forbidden)
    database = tmp_path / "absent.sqlite3"
    result = module.main(["--db", str(database), "--timezone", "Europe/Kyiv", "--model", "synthetic:3b", "--json"])
    output = capsys.readouterr()
    assert result == 0 and json.loads(output.out)["status"] == "DISABLED" and output.err == ""
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("mode", ["help", "disabled", "enabled"])
def test_module_and_disabled_execution_work_without_optional_adapters(tmp_path, mode):
    database = tmp_path / "absent.sqlite3"
    script = """
import importlib.abc, runpy, sys
class Blocked(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname.split('.')[0] in ('mcp', 'anyio', 'jsonschema', 'tkinter'):
            raise ImportError('PrivateOptionalDependencySentinel')
sys.meta_path.insert(0, Blocked())
sys.argv = ['notesandtasks.mcp_agent', *sys.argv[1:]]
runpy.run_module('notesandtasks.mcp_agent', run_name='__main__')
"""
    options = ["--help"] if mode == "help" else ["--db", str(database), "--timezone", "Europe/Kyiv", "--json"]
    if mode == "enabled":
        options += ["--enable", "--model", "synthetic:3b"]
    process = subprocess.run([sys.executable, "-c", script, *options], input="", capture_output=True, text=True, timeout=15)
    assert process.returncode == (1 if mode == "enabled" else 0)
    if mode == "disabled":
        assert json.loads(process.stdout)["status"] == "DISABLED"
    if mode == "enabled":
        assert "MCP support" in process.stderr and process.stdout == ""
    else:
        assert process.stderr == ""
    assert "Traceback" not in process.stderr and "PrivateOptionalDependencySentinel" not in process.stderr
    assert list(tmp_path.iterdir()) == []


def test_actual_headless_f3_cli_uses_mcp_and_local_provider_then_queue_is_idle(server, tmp_path):
    url, provider = server
    database, trace = tmp_path / "synthetic.sqlite3", tmp_path / "wire.chat.jsonl"
    note = seed(database)
    provider["responses"] = [extraction(note.id), assistant(content="Invented success")]
    process = execute(database, "--enable", "--model", "synthetic:3b", "--base-url", url, "--json", "--protocol-trace", str(trace))
    assert process.returncode == 0 and process.stderr == "", process.stderr
    reply = json.loads(process.stdout)
    result = reply["events"][0]
    assert reply["status"] == "PROCESSED" and result["status"] == "COMPLETED" and "3 committed" in result["message"]
    assert "Invented" not in result["message"] and len(snapshot(database)["tasks"]) == 3
    assert len(provider["requests"]) == 2 and len(provider["requests"][0]["tools"]) == 25
    assert provider["requests"][0]["options"] == {"temperature": 0}
    records = [json.loads(line) for line in trace.read_text().splitlines()]
    assert sum(row.get("kind") == "protocol_request" and row.get("tool") == "create_task" for row in records) == 3
    assert all(row["configuration"] == "AGENT_MCP" for row in records)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT DISTINCT configuration FROM audit_records WHERE operation='create_task'").fetchall() == [("AGENT_MCP",)]
    before = snapshot(database)
    replay = execute(database, "--enable", "--model", "synthetic:3b", "--base-url", url, "--json")
    assert replay.returncode == 0 and json.loads(replay.stdout)["events"] == []
    assert len(provider["requests"]) == 2 and snapshot(database) == before


def test_human_preview_then_live_and_selected_replay_use_the_same_event(server, tmp_path):
    url, provider = server
    database = tmp_path / "synthetic.sqlite3"
    note = seed(database)
    provider["responses"] = [extraction(note.id), assistant(), extraction(note.id), assistant()]
    preview = execute(database, "--enable", "--dry-run", "--model", "synthetic:3b", "--base-url", url, "--max-attempts", "1")
    assert preview.returncode == 0 and "DRY_RUN" in preview.stdout and "Review literature" in preview.stdout
    assert "Proposed only:" in preview.stdout and snapshot(database)["tasks"] == []
    with sqlite3.connect(database) as connection:
        event = connection.execute("SELECT id FROM events").fetchone()[0]
        assert connection.execute("SELECT status FROM events").fetchone() == ("PENDING",)
        assert connection.execute("SELECT count(*) FROM agent_state").fetchone() == (0,)
    live = execute(database, "--enable", "--model", "synthetic:3b", "--base-url", url, "--event-id", event, "--json", "--max-attempts", "1")
    assert live.returncode == 0 and json.loads(live.stdout)["events"][0]["attempts"] == 1
    replay = execute(database, "--enable", "--model", "synthetic:3b", "--base-url", url, "--event-id", event, "--json")
    assert replay.returncode == 0 and json.loads(replay.stdout)["events"][0]["status"] == "COMPLETED"
    assert len(provider["requests"]) == 4 and len(snapshot(database)["tasks"]) == 3


def test_invalid_service_operation_is_json_failure_without_model_success_prose(server, tmp_path):
    url, provider = server
    database = tmp_path / "synthetic.sqlite3"
    note = seed(database)
    before = snapshot(database)
    provider["responses"] = [assistant(call("create_task", title=" ", note_id=str(note.id)), content="All succeeded")]
    process = execute(database, "--enable", "--model", "synthetic:3b", "--base-url", url, "--json")
    assert process.returncode == 1 and process.stderr == ""
    result = json.loads(process.stdout)["events"][0]
    assert result["status"] == "FAILED" and result["error"]["code"] == "INVALID_ARGUMENT"
    assert "0 committed" in result["message"] and "All succeeded" not in process.stdout
    assert snapshot(database) == before


@pytest.mark.parametrize("options", [
    ["--enable"], ["--max-attempts", "0"], ["--max-steps", "0"], ["--timezone", "Invalid/Zone"],
    ["--enable", "--model", "synthetic:3b", "--base-url", "https://example.com"],
    ["--enable", "--model", "synthetic:cloud"], ["--timeout", "nan"], ["--timeout", "0"],
    ["--mcp-timeout", "nan"], ["--mcp-timeout", "0"], ["--session-timeout", "inf"],
    ["--session-timeout", "0"], ["--event-id", "invalid"],
])
def test_invalid_cli_configuration_fails_before_storage_or_protocol(tmp_path, options):
    database = tmp_path / "absent.sqlite3"
    process = execute(database, *options)
    assert process.returncode == 2 and process.stdout == "" and process.stderr
    assert "Traceback" not in process.stderr and list(tmp_path.iterdir()) == []


def test_unavailable_database_is_a_sanitized_operational_failure(tmp_path):
    result = execute(tmp_path, "--enable", "--model", "synthetic:3b")
    assert result.returncode == 1 and "storage" in result.stderr.lower()
    assert "Traceback" not in result.stderr and result.stdout == ""


def test_busy_worker_cli_returns_exit_one_without_provider_work(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    seed(database)
    with Agent(database, calendar_timezone="Europe/Kyiv", provider=None, enabled=True):
        process = execute(database, "--enable", "--model", "synthetic:3b", "--json")
    assert process.returncode == 1 and json.loads(process.stdout)["status"] == "BUSY"
    assert snapshot(database)["tasks"] == [] and "Traceback" not in process.stderr


def test_cli_mcp_timeout_bounds_actual_inflight_call_and_reconciles(tmp_path, monkeypatch, capfd):
    from tests.test_mcp_agent_reconciliation import fault_tools
    database = tmp_path / "synthetic.sqlite3"
    note = seed(database)
    module = importlib.import_module("notesandtasks.mcp_agent")
    provider = Scripted(assistant(call("create_task", title="Submit the article", note_id=str(note.id))))
    monkeypatch.setattr("notesandtasks.providers.OllamaProvider", lambda *args, **kwargs: provider)
    def transport(agent):
        remote = fault_tools(database, tmp_path / "wire.chat.jsonl", tmp_path / "peer.jsonl", "domain_timeout",
            timeout=agent.options["timeout"])
        enter = remote.__enter__
        def checked_enter():
            try:
                return enter()
            except Exception as error:
                raise AssertionError("Fault peer failed before the intended in-flight call") from error
        remote.__enter__ = checked_enter
        return remote
    monkeypatch.setattr(module.MCPAgent, "_new_tools", transport)
    start = time.monotonic()
    code = module.main(["--db", str(database), "--timezone", "Europe/Kyiv", "--enable", "--model", "synthetic:3b",
        "--mcp-timeout", "1", "--json"])
    elapsed = time.monotonic() - start
    output = capfd.readouterr()
    assert code == 1 and elapsed < 6  # Bounds the deliberate 60-second peer stall, with cleanup allowance.
    result = json.loads(output.out)["events"][0]
    assert result["status"] == "ROLLED_BACK" and result["attempts"] == 1
    assert len(provider.requests) == 1 and snapshot(database)["tasks"] == []


@pytest.fixture
def delayed_provider():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def reply(self, value):
            raw = json.dumps(value).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw)
            except BrokenPipeError:
                pass
        def do_GET(self):
            self.reply({"models": [{"name": "synthetic:3b", "details": {"format": "gguf"}}]})
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            time.sleep(0.4)
            self.reply({"message": assistant(), "done": True})
    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{http.server_port}"
    http.shutdown()
    http.server_close()
    thread.join(timeout=5)


@pytest.mark.parametrize("options,code", [(["--timeout", "0.05"], "PROVIDER_ERROR"),
    (["--timeout", "2", "--session-timeout", "0.15"], "OPERATIONAL_ERROR")])
def test_provider_and_session_deadlines_report_actual_abort(delayed_provider, tmp_path, options, code):
    database = tmp_path / "synthetic.sqlite3"
    seed(database)
    process = execute(database, "--enable", "--model", "synthetic:3b", "--base-url", delayed_provider, "--json", *options)
    assert process.returncode == 1 and "Traceback" not in process.stderr
    result = json.loads(process.stdout)["events"][0]
    assert result["status"] == "RETRY_PENDING" and result["error"]["code"] == code
    assert snapshot(database)["tasks"] == []
