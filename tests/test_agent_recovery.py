"""Replay, abrupt death before atomic commit, retry bounds and worker exclusion."""

import os
import sqlite3
import subprocess
import sys
from uuid import UUID

import pytest

from tests.test_agent import make_agent
from tests.test_agent_workflows import create_source, extraction
from tests.test_chatbot import Scripted, assistant
from tests.test_events import note_api, notes, event_rows
from tests.test_tasks import clock, database, snapshot


def test_completed_event_replay_including_restart_never_calls_model_or_duplicates(notes,note_api,database,clock):
    source = create_source(notes,note_api)
    event = UUID(event_rows(database)[0][0])
    with make_agent(database,Scripted(extraction(source.id),assistant()),clock,enabled=True) as worker:
        assert worker.run_pending().events[0].status == "COMPLETED"
    before = snapshot(database)
    for _ in range(3):
        provider = Scripted()
        with make_agent(database,provider,clock,enabled=True) as worker:
            replay = worker.run_pending(event_id=event).events[0]
            assert replay.status == "COMPLETED" and replay.attempts == 1 and replay.results == ()
            assert worker.run_pending().events == ()
        assert provider.requests == [] and snapshot(database) == before


@pytest.mark.parametrize("maximum",[1,2])
def test_abrupt_death_before_atomic_completion_rolls_back_and_respects_retry_limit(notes,note_api,database,clock,maximum):
    """TC-A07 permitted atomic alternative: crash after inserts but before outer commit."""
    source = create_source(notes,note_api)
    before = snapshot(database)
    child = subprocess.run([sys.executable,"-m","tests.agent_crash_worker",str(database),str(source.id),str(maximum)],
                           capture_output=True,text=True,timeout=20)
    assert child.returncode == 87,child.stderr
    assert snapshot(database) == before and event_rows(database)[0][4] == "RUNNING"
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT attempts FROM agent_state").fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM audit_records WHERE operation='create_task'").fetchone() == (0,)
        connection.execute("DROP TRIGGER crash_before_completion")
    provider = Scripted(extraction(source.id),assistant()) if maximum==2 else Scripted()
    with make_agent(database,provider,clock,enabled=True,max_attempts=maximum) as worker:
        result = worker.run_pending().events[0]
    if maximum==1:
        assert result.status == "FAILED" and result.error["code"] == "ATTEMPT_LIMIT"
        assert result.attempts == 1 and provider.requests == [] and snapshot(database) == before
    else:
        assert result.status == "COMPLETED" and result.attempts == 2
        assert len(snapshot(database)["tasks"]) == 3
    with make_agent(database,Scripted(),clock,enabled=True,max_attempts=maximum) as worker:
        assert worker.run_pending().events == ()


def test_transient_core_failure_can_retry_without_committed_partial_effects(notes,note_api,database,clock):
    source = create_source(notes,note_api)
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TRIGGER fail_task BEFORE INSERT ON tasks BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
    before = snapshot(database)
    with make_agent(database,Scripted(extraction(source.id)),clock,enabled=True) as worker:
        first = worker.run_pending().events[0]
    assert first.status == "RETRY_PENDING" and first.error["code"] == "OPERATIONAL_ERROR"
    assert snapshot(database) == before
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER fail_task")
    with make_agent(database,Scripted(extraction(source.id),assistant()),clock,enabled=True) as worker:
        second = worker.run_pending().events[0]
    assert second.status == "COMPLETED" and second.attempts == 2
    assert len(snapshot(database)["tasks"]) == 3


def test_competing_process_returns_busy_without_provider_or_storage_execution(notes,note_api,database,clock):
    create_source(notes,note_api)
    script = """
import sys
from notesandtasks.agent import Agent
from tests.test_chatbot import Scripted
provider=Scripted()
with Agent(sys.argv[1],calendar_timezone='Europe/Kyiv',provider=provider,enabled=True) as worker:
    result=worker.run_pending()
    assert result.status=='BUSY' and result.events==()
assert provider.requests==[]
"""
    with make_agent(database,Scripted(),clock,enabled=True):
        child = subprocess.run([sys.executable,"-c",script,str(database)],capture_output=True,text=True,timeout=10)
    assert child.returncode == 0,child.stderr
    with make_agent(database,Scripted(assistant()),clock,enabled=True) as worker:
        assert worker.run_pending().events[0].status == "COMPLETED"


def test_lock_is_released_after_provider_interruption(notes,note_api,database,clock):
    create_source(notes,note_api)
    class Interrupted:
        def complete(self,*args):
            raise KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        with make_agent(database,Interrupted(),clock,enabled=True) as worker:
            worker.run_pending()
    with make_agent(database,Scripted(assistant()),clock,enabled=True) as worker:
        assert worker.run_pending().events[0].status == "COMPLETED"
