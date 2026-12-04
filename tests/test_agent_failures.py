"""Explicit model, core and provider failure outcomes; no guessed success."""

import sqlite3

import pytest

from tests.test_agent import make_agent
from tests.test_agent_workflows import create_source
from tests.test_chatbot import Scripted, assistant, call
from tests.test_events import note_api, notes, event_rows
from tests.test_tasks import clock, database, snapshot


@pytest.mark.parametrize("response", [None, {}, {"role":"user","content":"wrong"},
    {"role":"assistant","tool_calls":"wrong"}, assistant({"function":{"name":"create_task","arguments":"wrong"}})])
def test_invalid_response_is_recorded_without_mutation(notes,note_api,database,clock,response):
    create_source(notes,note_api)
    before = snapshot(database)
    with make_agent(database,Scripted(response),clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    assert result.status == "FAILED" and result.error["code"] == "MODEL_ERROR"
    assert snapshot(database) == before and event_rows(database)[0][4] == "FAILED"


def test_core_rejection_overrides_model_success_claim(notes,note_api,database,clock):
    source = create_source(notes,note_api)
    before = snapshot(database)
    provider = Scripted(assistant(call("create_task",title=" ",note_id=str(source.id)),content="Created successfully"))
    with make_agent(database,provider,clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    assert result.status == "FAILED" and result.error["code"] == "INVALID_ARGUMENT"
    assert snapshot(database) == before and "Created successfully" not in result.message


def test_deleted_source_is_skipped_without_calling_provider(notes,note_api,database,clock):
    source = create_source(notes,note_api)
    notes.delete_note(source.id)
    provider = Scripted()
    before = snapshot(database)
    with make_agent(database,provider,clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    assert result.status == "SKIPPED" and result.error["code"] == "NOT_FOUND"
    assert provider.requests == [] and snapshot(database) == before


def test_provider_failure_is_private_and_attempts_are_bounded_across_restart(notes,note_api,database,clock):
    create_source(notes,note_api)
    before = snapshot(database)
    provider = Scripted(TimeoutError("PrivateProviderSentinel"),TimeoutError("PrivateProviderSentinel"))
    for expected_attempt, status in [(1,"RETRY_PENDING"),(2,"FAILED")]:
        with make_agent(database,provider,clock,enabled=True,max_attempts=2) as worker:
            result = worker.run_pending().events[0]
        assert result.attempts == expected_attempt and result.status == status
        assert result.error["code"] == "PROVIDER_ERROR" and "PrivateProviderSentinel" not in str(result)
    with make_agent(database,provider,clock,enabled=True,max_attempts=2) as worker:
        assert worker.run_pending().events == ()
    assert len(provider.requests) == 2 and snapshot(database) == before


def test_failure_after_provisional_create_rolls_back_entire_event(notes,note_api,database,clock):
    source = create_source(notes,note_api)
    provider = Scripted(assistant(call("create_task",title="Submit the article",note_id=str(source.id))),
                        RuntimeError("PrivateProviderSentinel"))
    before = snapshot(database)
    with make_agent(database,provider,clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    assert result.status == "RETRY_PENDING" and snapshot(database) == before
    creates = [row for row in result.results if row["tool"] == "create_task"]
    assert len(creates) == 1 and creates[0]["outcome"]["error"]["code"] == "ROLLED_BACK"
    assert "0 committed" in result.message
