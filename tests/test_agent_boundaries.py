"""Bounded planning and truthful replay/error metadata at application boundaries."""

from uuid import UUID,uuid4

import pytest

from tests.test_agent import make_agent
from tests.test_agent_workflows import create_source
from tests.test_agent_audit import records
from tests.test_chatbot import Scripted,assistant,call
from tests.test_events import note_api,notes,event_rows
from tests.test_tasks import clock,database,snapshot


def test_failed_replay_retains_recorded_error_without_reexecuting(notes,note_api,database,clock):
    create_source(notes,note_api)
    event=UUID(event_rows(database)[0][0])
    with make_agent(database,Scripted(None),clock,enabled=True) as worker:
        failed=worker.run_pending().events[0]
    before=records(database)
    provider=Scripted()
    with make_agent(database,provider,clock,enabled=True) as worker:
        replay=worker.run_pending(event_id=event).events[0]
    assert replay.status=="FAILED" and replay.error["code"]==failed.error["code"]=="MODEL_ERROR"
    assert replay.attempts==failed.attempts and provider.requests==[] and records(database)==before


@pytest.mark.parametrize("arguments",[{"question":" "},{"question":True},{"question":"Which?","extra":"PrivateSentinel"}])
def test_invalid_ambiguity_tool_has_matching_recorded_error(notes,note_api,database,clock,arguments):
    create_source(notes,note_api)
    with make_agent(database,Scripted(assistant(call("request_clarification",**arguments))),clock,enabled=True) as worker:
        result=worker.run_pending().events[0]
    assert result.error["code"]=="MODEL_ERROR"
    operation=next(row for row in records(database) if row["operation"]=="request_clarification")
    assert operation["error_code"]=="MODEL_ERROR" and "PrivateSentinel" not in repr(records(database))


def test_provider_read_loop_is_bounded_by_max_steps(notes,note_api,database,clock):
    create_source(notes,note_api)
    before=snapshot(database)
    provider=Scripted(assistant(call("list_notes")),assistant(call("list_notes")))
    with make_agent(database,provider,clock,enabled=True,max_steps=2) as worker:
        result=worker.run_pending().events[0]
    assert result.error["code"]=="STEP_LIMIT" and len(provider.requests)==2
    assert snapshot(database)==before


def test_excessive_call_batch_is_rejected_before_execution(notes,note_api,database,clock):
    create_source(notes,note_api)
    before=snapshot(database)
    with make_agent(database,Scripted(assistant(*[call("list_notes") for _ in range(33)])),clock,enabled=True) as worker:
        result=worker.run_pending().events[0]
    assert result.error["code"]=="MODEL_ERROR" and snapshot(database)==before
    assert not any(row["operation"]=="list_notes" for row in records(database))


def test_forbidden_call_after_valid_create_rolls_back_and_records_denial(notes,note_api,database,clock):
    source=create_source(notes,note_api)
    before=snapshot(database)
    provider=Scripted(assistant(call("create_task",title="Submit the article",note_id=str(source.id)),
                                call("delete_note",note_id=str(source.id))))
    with make_agent(database,provider,clock,enabled=True) as worker:
        result=worker.run_pending().events[0]
    assert result.error["code"]=="POLICY_DENIED" and snapshot(database)==before
    assert any(row["operation"]=="create_task" and row["outcome"]=="ROLLED_BACK" for row in records(database))
    assert any(row["operation"]=="delete_note" and row["policy_decision"]=="DENY" for row in records(database))


def test_unknown_or_malformed_event_identifier_never_calls_model(notes,note_api,database,clock):
    create_source(notes,note_api)
    before=snapshot(database)
    provider=Scripted()
    with make_agent(database,provider,clock,enabled=True) as worker:
        result=worker.run_pending(event_id=uuid4()).events[0]
        assert result.error["code"]=="NOT_FOUND"
        with pytest.raises(ValueError,match="UUID"):
            worker.run_pending(event_id="invalid")
    assert provider.requests==[] and snapshot(database)==before
