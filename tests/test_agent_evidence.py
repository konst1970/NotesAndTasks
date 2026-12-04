"""Autonomous source evidence and ambiguity checks, outside model permissions."""

import pytest

from tests.test_agent import make_agent
from tests.test_agent_workflows import create_source
from tests.test_chatbot import Scripted, assistant, call
from tests.test_chatbot_workflows import F3, F4
from tests.test_events import note_api, notes
from tests.test_tasks import clock, database, snapshot


@pytest.mark.parametrize("arguments", [
    {"title":"Invented unrelated task"},
    {"title":"Submit the article","due_date":"2026-12-25"},
    {"title":"Prepare results","due_date":"2026-12-15"},
    {"title":"Submit the article","priority":"HIGH"},
    {"title":"Submit the article","description":"Unsupported private instruction"},
])
def test_creation_fields_need_evidence_in_the_source_item(notes,note_api,database,clock,arguments):
    source = create_source(notes,note_api,F3)
    before = snapshot(database)
    provider = Scripted(assistant(call("create_task",note_id=str(source.id),**arguments)),assistant())
    with make_agent(database,provider,clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    assert result.status == "SKIPPED" and result.error["code"] == "UNSUPPORTED_TASK"
    assert snapshot(database) == before


def test_ambiguity_is_reported_headlessly_without_waiting_for_a_user(notes,note_api,database,clock):
    create_source(notes,note_api,F4)
    provider = Scripted(assistant(call("request_clarification",question="Which final date?")))
    before = snapshot(database)
    with make_agent(database,provider,clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    assert result.status == "SKIPPED" and result.error["code"] == "AMBIGUOUS"
    assert snapshot(database) == before
    assert any(tool["function"]["name"] == "request_clarification" for tool in provider.requests[0][1])


@pytest.mark.parametrize("deadline", [None,"2026-12-15","2026-12-20","2026-12-22"])
def test_conflicting_source_dates_cannot_be_silently_selected_or_cleared(notes,note_api,database,clock,deadline):
    source = create_source(notes,note_api,F4)
    provider = Scripted(assistant(call("create_task",title="Submit the article",due_date=deadline,note_id=str(source.id))),assistant())
    before = snapshot(database)
    with make_agent(database,provider,clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    assert result.status == "SKIPPED" and result.error["code"] == "AMBIGUOUS"
    assert snapshot(database) == before


def test_explicit_unicode_action_and_core_defaults_remain_supported(notes,note_api,database,clock):
    source = create_source(notes,note_api,"Підготувати огляд літератури.")
    provider = Scripted(assistant(call("create_task",title="Підготувати огляд літератури",note_id=str(source.id))),assistant())
    with make_agent(database,provider,clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    assert result.status == "COMPLETED"
    task = snapshot(database)["tasks"][0]
    assert task[2] == "Підготувати огляд літератури" and task[4:7] == ("MEDIUM","TODO",None)
