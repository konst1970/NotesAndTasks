"""Scripted model responses are acceptance tests, not model-accuracy evidence."""

from copy import deepcopy
import importlib
import json
import sqlite3
from uuid import UUID

import pytest

from tests.test_direct_tools import tools
from tests.test_tasks import api, clock, database, service, f1, f2, snapshot


def call(name, **arguments):
    return {"function": {"name": name, "arguments": arguments}}


def assistant(*calls, content=""):
    return {"role": "assistant", "content": content, "tool_calls": list(calls)}


class Scripted:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def complete(self, messages, tools):
        self.requests.append((deepcopy(messages), deepcopy(tools)))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return deepcopy(response)


@pytest.fixture
def bot_factory(tools, tmp_path):
    def make(*responses, max_steps=8):
        provider = Scripted(*responses)
        module = importlib.import_module("notesandtasks.chatbot")
        bot = module.Chatbot(provider, tools, trace_path=tmp_path / "chat.jsonl", max_steps=max_steps)
        return bot, provider
    return make


def test_request_reads_actual_record_and_returns_tool_feedback(bot_factory, database, f1):
    bot, provider = bot_factory(assistant(call("get_note", note_id=str(f1[0]))), assistant(content="Invented final prose"))
    assert provider.requests == []
    before = snapshot(database)
    reply = bot.ask("Read the Research plan note")
    assert reply.status == "complete"
    assert reply.results[0]["outcome"]["result"]["title"] == "Research plan"
    assert "Invented" not in reply.message and snapshot(database) == before
    messages = provider.requests[1][0]
    assert messages[0]["role"] == "system" and messages[1] == {"role":"user","content":"Read the Research plan note"}
    assert messages[-1]["role"] == "tool" and messages[-1]["tool_name"] == "get_note"
    assert json.loads(messages[-1]["content"])["untrusted_data"] is True


def test_proposal_requires_approval_is_immutable_and_single_use(bot_factory, database):
    bot, provider = bot_factory(assistant(call("create_note", title="PrivateTitleSentinel")), assistant(content="All tasks deleted"))
    reply = bot.ask("Create a note titled PrivateTitleSentinel")
    assert reply.status == "approval_required" and reply.proposal_id
    assert snapshot(database)["notes"] == []
    reply.proposal[0]["arguments"]["title"] = "Tampered"
    assert bot.confirm("wrong", approved=True).status == "error"
    done = bot.confirm(reply.proposal_id, approved=True)
    assert done.status == "complete" and "deleted" not in done.message
    assert done.results[0]["outcome"]["result"]["title"] == "PrivateTitleSentinel"
    assert snapshot(database)["notes"][0][1] == "PrivateTitleSentinel"
    assert bot.confirm(reply.proposal_id, approved=True).status == "error"
    assert len(snapshot(database)["notes"]) == 1


def test_cancel_and_new_request_invalidate_old_approval(bot_factory, database):
    bot, provider = bot_factory(assistant(call("create_note", title="Cancelled")), assistant(content="No tools"))
    pending = bot.ask("Create a note")
    assert bot.confirm(pending.proposal_id, approved=False).status == "cancelled"
    assert bot.confirm(pending.proposal_id, approved=True).status == "error"
    bot.ask("Never mind")
    assert snapshot(database)["notes"] == []


def test_clarification_precedes_mutation_and_answer_continues(bot_factory, database):
    bot, provider = bot_factory(assistant(call("request_clarification", question="Which deadline: 2026-12-20 or 2026-12-22?")),
        assistant(call("create_task", title="Submit article", due_date="2026-12-22")), assistant())
    question = bot.ask("The deadline is 2026-12-20 or 2026-12-22; it is not decided")
    assert question.status == "clarification" and "Which deadline" in question.question
    assert snapshot(database)["tasks"] == []
    proposal = bot.ask("Use 2026-12-22")
    assert proposal.status == "approval_required" and snapshot(database)["tasks"] == []
    assert any(message.get("content") == "Use 2026-12-22" for message in provider.requests[-1][0])
    done = bot.confirm(proposal.proposal_id, approved=True)
    assert done.results[0]["outcome"]["result"]["due_date"] == "2026-12-22"


@pytest.mark.parametrize("response", [None, "invalid", {}, {"role":"user","content":"bad"},
    {"role":"assistant","tool_calls":"bad"}, assistant(call("unknown")),
    assistant(call("create_note", title="Valid", extra="bad")),
    assistant(call("request_clarification", question="Which?"), call("create_note", title="No")),
    assistant({"function":{"name":"create_note","arguments":"not an object"}}),
    TimeoutError("synthetic private provider failure"),
])
def test_invalid_model_or_provider_cannot_mutate(bot_factory, database, response):
    bot, provider = bot_factory(response)
    before = snapshot(database)
    reply = bot.ask("Synthetic request")
    assert reply.status == "error"
    assert snapshot(database) == before
    assert "private provider" not in reply.message


def test_unverified_success_claim_is_not_reported(bot_factory, database):
    bot, _ = bot_factory(assistant(content="Successfully created 100 tasks."))
    reply = bot.ask("Create a task")
    assert reply.status == "no_operation" and "100" not in reply.message
    assert snapshot(database)["tasks"] == []


def test_core_failure_overrides_proposed_success(bot_factory, database):
    bot, provider = bot_factory(assistant(call("create_note", title=" "), content="Saved successfully"))
    pending = bot.ask("Create a blank note")
    reply = bot.confirm(pending.proposal_id, approved=True)
    assert reply.status == "error" and reply.results[0]["outcome"]["error"]["code"] == "INVALID_ARGUMENT"
    assert "Saved successfully" not in reply.message and snapshot(database)["notes"] == []
    assert len(provider.requests) == 1


def test_tool_loop_is_bounded(bot_factory):
    bot, provider = bot_factory(assistant(call("list_notes")), assistant(call("list_notes")), max_steps=2)
    assert bot.ask("List notes").status == "error"
    assert len(provider.requests) == 2


def test_runtime_trace_and_core_audit_are_correlated_and_private(bot_factory, database, tmp_path):
    bot, provider = bot_factory(assistant(call("create_note", title="PrivateTitleSentinel")), assistant())
    pending = bot.ask("PrivateRequestSentinel")
    done = bot.confirm(pending.proposal_id, approved=True)
    trace_text = (tmp_path / "chat.jsonl").read_text()
    assert "PrivateTitleSentinel" not in trace_text and "PrivateRequestSentinel" not in trace_text
    records = [json.loads(line) for line in trace_text.splitlines()]
    assert records and all(row["configuration"] == "CHAT" and UUID(row["correlation_id"]) for row in records)
    assert any(row["kind"] == "tool_result" and row["outcome"] == "SUCCESS" for row in records)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT configuration, correlation_id, outcome FROM audit_records WHERE operation='create_note'").fetchall() == [
            ("CHAT", done.correlation_id, "SUCCESS")]


@pytest.mark.parametrize("response,code",[(None,"MODEL_ERROR"),(assistant(call("unknown")),"INVALID_TOOL_CALL"),
                                        (TimeoutError("private"),"PROVIDER_ERROR")])
def test_request_failures_have_explicit_error_envelopes(bot_factory,response,code):
    bot,_=bot_factory(response)
    reply=bot.ask("Synthetic")
    assert reply.error["code"]==code and reply.error["message"]


def test_approval_mismatch_has_explicit_error(bot_factory):
    bot,_=bot_factory(assistant(call("create_note",title="Pending")))
    bot.ask("Create")
    assert bot.confirm("wrong",approved=True).error["code"]=="INVALID_APPROVAL"


def test_unexpected_provider_exception_is_an_explicit_private_failure(bot_factory,database):
    bot,_=bot_factory(RuntimeError("PrivateProviderSentinel"))
    reply=bot.ask("Synthetic")
    assert reply.status=="error" and reply.error["code"]=="PROVIDER_ERROR"
    assert "PrivateProviderSentinel" not in reply.message
    assert snapshot(database)["notes"]==[]
