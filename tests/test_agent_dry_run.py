"""Approved reusable previews: no domain effects and no live attempt consumption."""

import sqlite3

from tests.test_agent import make_agent
from tests.test_agent_workflows import create_source, extraction
from tests.test_agent_audit import records
from tests.test_chatbot import Scripted, assistant, call
from tests.test_events import note_api, notes, event_rows
from tests.test_tasks import clock, database, snapshot


def test_dry_run_proposes_without_invoking_mutating_service_or_consuming_event(notes,note_api,database,clock,monkeypatch):
    source = create_source(notes,note_api)
    before,events = snapshot(database),event_rows(database)
    with make_agent(database,Scripted(extraction(source.id),assistant()),clock,enabled=True,dry_run=True) as worker:
        def forbidden(*args,**kwargs):
            raise AssertionError("Dry-run must not execute create_task")
        monkeypatch.setattr(worker.tools._tools["create_task"].handler.__self__,"create_task",forbidden)
        # The registry stores the bound handler; spy on the execution boundary too.
        execute = worker.tools.execute
        def checked(name,arguments,**options):
            assert name != "create_task"
            return execute(name,arguments,**options)
        monkeypatch.setattr(worker.tools,"execute",checked)
        result = worker.run_pending().events[0]
    assert result.status == "DRY_RUN" and result.attempts == 0 and result.error is None
    assert len(result.proposal) == 3 and all(row["name"]=="create_task" for row in result.proposal)
    assert all(not row["outcome"]["ok"] for row in result.results if row["tool"]=="create_task")
    assert snapshot(database) == before and event_rows(database) == events
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM agent_state").fetchone() == (0,)
    assert records(database)[-1]["processing_status"] == "DRY_RUN"


def test_repeated_dry_runs_allow_one_later_live_execution(notes,note_api,database,clock):
    source = create_source(notes,note_api)
    for _ in range(2):
        with make_agent(database,Scripted(extraction(source.id),assistant()),clock,enabled=True,dry_run=True) as worker:
            assert worker.run_pending().events[0].status == "DRY_RUN"
        assert snapshot(database)["tasks"] == [] and event_rows(database)[0][4] == "PENDING"
    with make_agent(database,Scripted(extraction(source.id),assistant()),clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    assert result.status == "COMPLETED" and result.attempts == 1
    assert len(snapshot(database)["tasks"]) == 3
    with make_agent(database,Scripted(),clock,enabled=True) as worker:
        assert worker.run_pending().events == ()


def test_failed_dry_run_preserves_live_status_and_retry_budget(notes,note_api,database,clock):
    source = create_source(notes,note_api)
    events,before = event_rows(database),snapshot(database)
    with make_agent(database,Scripted(TimeoutError("Synthetic")),clock,enabled=True,dry_run=True) as worker:
        result = worker.run_pending().events[0]
    assert result.error["code"] == "PROVIDER_ERROR" and result.attempts == 0
    assert event_rows(database) == events and snapshot(database) == before
    with make_agent(database,Scripted(extraction(source.id),assistant()),clock,enabled=True,max_attempts=1) as worker:
        assert worker.run_pending().events[0].status == "COMPLETED"


def test_preview_still_obeys_explicit_enable_and_default_policy(notes,note_api,database,clock):
    source = create_source(notes,note_api)
    provider=Scripted()
    with make_agent(database,provider,clock,dry_run=True) as worker:
        assert worker.run_pending().status == "DISABLED"
    assert provider.requests == []
    with make_agent(database,Scripted(assistant(call("delete_note",note_id=str(source.id)))),clock,enabled=True,dry_run=True) as worker:
        result=worker.run_pending().events[0]
    assert result.error["code"]=="POLICY_DENIED" and event_rows(database)[0][4]=="PENDING"
