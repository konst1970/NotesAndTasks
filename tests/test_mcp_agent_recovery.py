"""Process death, retry budgets, worker exclusion and stale session evidence."""

from contextlib import suppress
from copy import deepcopy
import fcntl
import json
import os
import select
import signal
import sqlite3
import subprocess
import sys
import time

import pytest
pytest.importorskip("mcp")
import anyio
from mcp import Client

from notesandtasks.agent import Agent
from notesandtasks.events import EventStore
from notesandtasks.mcp_agent_tools import AgentMCPTools
from notesandtasks.mcp_tools import MCPConnectionError
from tests.test_mcp_agent_reconciliation import fault_tools
from tests.test_mcp_agent_server import seed, control, metadata
from tests.test_tasks import snapshot


def wait_fenced(database):
    deadline = time.monotonic() + 10
    with database.with_name(database.name + ".agent.lock").open("a") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(lock, fcntl.LOCK_UN)
                return
            except BlockingIOError:
                assert time.monotonic() < deadline, "Old worker did not release its exclusion lock"
                time.sleep(0.02)


def normal(database, trace, **options):
    return AgentMCPTools(database, calendar_timezone="Europe/Kyiv", enabled=True, trace_path=trace, **options)


@pytest.mark.parametrize("target", ["client", "server"])
@pytest.mark.parametrize("maximum", [1, 2])
def test_actual_process_death_rolls_back_then_respects_persistent_budget(tmp_path, target, maximum):
    """TC-AM03/04/10: kill after actual task writes and before completion."""
    database = tmp_path / "synthetic.sqlite3"
    note, event = seed(database)
    before = snapshot(database)
    worker = subprocess.Popen([sys.executable, "-m", "tests.mcp_agent_crash_worker", str(database),
        str(tmp_path / "wire.chat.jsonl"), str(tmp_path / "peer.jsonl"), str(maximum)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    server_fd = None
    try:
        assert select.select([worker.stdout], [], [], 15)[0], "Client startup timed out"
        ready = json.loads(worker.stdout.readline())
        assert ready["client_pid"] == worker.pid and ready["event_id"] == event
        server_fd = os.pidfd_open(ready["server_pid"])
        if target == "server":
            signal.pidfd_send_signal(server_fd, signal.SIGKILL)
        worker.kill()
        assert worker.wait(timeout=15) == -signal.SIGKILL
        wait_fenced(database)
        assert snapshot(database) == before
        with sqlite3.connect(database) as connection:
            assert connection.execute("SELECT attempts FROM agent_state").fetchone() == (1,)
            assert connection.execute("SELECT count(*) FROM audit_records WHERE operation='create_task'").fetchone() == (0,)
        with normal(database, tmp_path / "recovery.chat.jsonl", max_attempts=maximum) as remote:
            begin = remote.control("begin", event_id=event)
            if maximum == 1:
                if begin["ok"]:
                    # EOF cleanup can already mark the exhausted attempt FAILED.
                    assert begin["result"]["session"] is None
                    assert begin["result"]["status"] == "FAILED"
                else:
                    assert begin["error"]["code"] == "ATTEMPT_LIMIT"
                state = remote.control("state", event_id=event)["result"]
                assert state["attempts"] == 1 and state["status"] == "FAILED"
                assert state["error_code"] in ("OPERATIONAL_ERROR", "ATTEMPT_LIMIT")
            else:
                assert begin["result"]["session"]["attempt"] == 2
                assert remote.execute("create_task", {"title": "Submit the article", "note_id": note})["ok"]
                assert remote.control("complete")["result"]["status"] == "COMPLETED"
        expected = 1 if maximum == 2 else 0
        for _ in range(2):
            with normal(database, tmp_path / "replay.chat.jsonl", max_attempts=maximum) as remote:
                replay = remote.control("begin", event_id=event)["result"]
                assert replay["session"] is None and replay["status"] == ("COMPLETED" if expected else "FAILED")
            assert len(snapshot(database)["tasks"]) == expected
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.wait(timeout=15)
        if server_fd is not None:
            with suppress(ProcessLookupError):
                signal.pidfd_send_signal(server_fd, signal.SIGKILL)
            os.close(server_fd)
        worker.stdout.close()
        worker.stderr.close()


def test_cancelled_inflight_request_never_commits_provisional_effects(tmp_path):
    database, marker = tmp_path / "synthetic.sqlite3", tmp_path / "peer.jsonl"
    note, event = seed(database)
    parameters = fault_tools(database, tmp_path / "wire.chat.jsonl", marker, "domain_timeout").parameters
    async def check():
        async with Client(parameters, mode="legacy", read_timeout_seconds=10) as client:
            binding = (await control(client, "begin", event_id=event))["result"]["session"]
            async def request():
                await client.session.call_tool("create_task", {"title": "Submit the article", "note_id": note}, meta=metadata(binding))
            async with anyio.create_task_group() as group:
                group.start_soon(request)
                with anyio.fail_after(10):
                    while not any(json.loads(line)["phase"] == "task_provisional" for line in marker.read_text().splitlines()):
                        await anyio.sleep(0.01)
                group.cancel_scope.cancel()
    anyio.run(check)
    wait_fenced(database)
    assert snapshot(database)["tasks"] == []


def test_a5_and_a6_workers_exclude_each_other_without_extra_claims(tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    _, event = seed(database)
    script = """
import sys
from notesandtasks.agent import Agent
with Agent(sys.argv[1], calendar_timezone='Europe/Kyiv', provider=None, enabled=True) as worker:
    assert worker.run_pending().status == 'BUSY'
"""
    with normal(database, tmp_path / "wire.chat.jsonl") as remote:
        remote.control("begin", event_id=event)
        child = subprocess.run([sys.executable, "-c", script, str(database)], capture_output=True, text=True, timeout=15)
        assert child.returncode == 0, child.stderr
        with pytest.raises(MCPConnectionError):
            with normal(database, tmp_path / "competing.chat.jsonl"):
                pytest.fail("A competing A6 worker acquired the lock")
        assert remote.control("state", event_id=event)["result"]["attempts"] == 1
        remote.control("abort", error_code="PROVIDER_ERROR")
    with Agent(database, calendar_timezone="Europe/Kyiv", provider=None, enabled=True):
        with pytest.raises(MCPConnectionError):
            with normal(database, tmp_path / "competing-again.chat.jsonl"):
                pytest.fail("A6 acquired the A5-owned lock")


@pytest.mark.parametrize("stale", ["whole_binding", "token_only"])
def test_stale_session_after_restart_cannot_authorize_new_attempt(tmp_path, stale):
    database = tmp_path / "synthetic.sqlite3"
    note, event = seed(database)
    with normal(database, tmp_path / "first.chat.jsonl") as remote:
        old = deepcopy(remote.control("begin", event_id=event)["result"]["session"])
        assert remote.execute("create_task", {"title": "Submit the article", "note_id": note})["ok"]
    assert snapshot(database)["tasks"] == []
    with normal(database, tmp_path / "second.chat.jsonl") as remote:
        current = remote.control("begin", event_id=event)["result"]["session"]
        assert current["attempt"] == 2 and current["token"] != old["token"]
        forged = old if stale == "whole_binding" else {**current, "token": old["token"]}
        async def send():
            return await remote._client.session.call_tool("create_task", {"title": "Submit the article", "note_id": note}, meta=metadata(forged))
        assert remote._portal.call(send).structured_content["error"]["code"] == "INVALID_SESSION"
        assert remote.execute("create_task", {"title": "Submit the article", "note_id": note})["ok"]
        assert remote.control("complete")["result"]["status"] == "COMPLETED"
        assert remote.control("complete", session=current)["error"]["code"] == "INVALID_SESSION"
    assert len(snapshot(database)["tasks"]) == 1


@pytest.mark.parametrize("failure", ["completion", "core_audit", "event_audit"])
def test_storage_failures_roll_back_and_allow_only_a_bounded_later_retry(tmp_path, failure):
    database = tmp_path / "synthetic.sqlite3"
    note, event = seed(database)
    EventStore(database).close()  # Create the real audit schema before injecting a trigger.
    clauses = {
        "completion": "BEFORE UPDATE OF status ON events WHEN NEW.status='COMPLETED'",
        "core_audit": "BEFORE INSERT ON audit_records WHEN NEW.operation='create_task'",
        "event_audit": "BEFORE INSERT ON agent_records WHEN NEW.operation!='event'",
    }
    with sqlite3.connect(database) as connection:
        connection.execute(f"CREATE TRIGGER injected_failure {clauses[failure]} BEGIN SELECT RAISE(ABORT,'PrivateStorageSentinel'); END")
    with normal(database, tmp_path / "failed.chat.jsonl") as remote:
        remote.control("begin", event_id=event)
        created = remote.execute("create_task", {"title": "Submit the article", "note_id": note})
        result = created if failure == "core_audit" else remote.control("complete")
        if failure == "event_audit":
            assert result["error"]["code"] == "OUTCOME_UNKNOWN"
        elif failure == "core_audit":
            assert result["error"]["code"] == "AUDIT_ERROR"
        else:
            assert result["result"]["status"] == "RETRY_PENDING"
        assert "PrivateStorageSentinel" not in str(result)
        resolution = remote.reconcile(event)
        assert resolution["result"]["status"] == "ROLLED_BACK"
    assert snapshot(database)["tasks"] == []
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT attempts FROM agent_state").fetchone() == (1,)
        connection.execute("DROP TRIGGER injected_failure")
    with normal(database, tmp_path / "success.chat.jsonl") as remote:
        assert remote.control("begin", event_id=event)["result"]["session"]["attempt"] == 2
        assert remote.execute("create_task", {"title": "Submit the article", "note_id": note})["ok"]
        assert remote.control("complete")["result"]["status"] == "COMPLETED"
    assert len(snapshot(database)["tasks"]) == 1
