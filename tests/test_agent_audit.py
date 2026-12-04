"""Durable metadata-only agent proposal, policy, result and processing evidence."""

from datetime import datetime
import json
import sqlite3
from uuid import UUID

import pytest

from tests.test_agent import make_agent
from tests.test_agent_workflows import create_source
from tests.test_chatbot import Scripted, assistant, call
from tests.test_events import note_api, notes, event_rows
from tests.test_tasks import clock, database, snapshot


def records(database):
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute("SELECT * FROM agent_records ORDER BY rowid")]


@pytest.mark.parametrize("denied",[False,True])
def test_event_records_correlate_proposals_policy_actual_results_and_final_status(notes,note_api,database,clock,denied):
    source = create_source(notes,note_api,"PrivateContentSentinel. Submit the article.")
    proposed = call("delete_note",note_id=str(source.id)) if denied else call("create_task",title="Submit the article",note_id=str(source.id))
    with make_agent(database,Scripted(assistant(proposed),assistant()),clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    rows = records(database)
    assert rows and all(UUID(row["id"]) for row in rows)
    assert all(row["configuration"] == "AGENT" and row["event_id"] == result.event_id
               and row["correlation_id"] == result.correlation_id for row in rows)
    assert all(datetime.fromisoformat(row["timestamp"]).utcoffset().total_seconds() == 0 for row in rows)
    assert rows[0]["processing_status"] == "RUNNING" and rows[-1]["processing_status"] == result.status
    relevant = [row for row in rows if row["operation"] == ("delete_note" if denied else "create_task")]
    assert len(relevant) == 1
    row = relevant[0]
    assert row["policy_decision"] == ("DENY" if denied else "ALLOW")
    assert row["outcome"] == ("REJECTED" if denied else "SUCCESS")
    assert json.loads(row["proposed_fields"]) == (["note_id"] if denied else ["note_id","title"])
    assert len(json.loads(row["entity_ids"])) == (0 if denied else 1)
    assert "PrivateContentSentinel" not in repr(rows) and "Submit the article" not in repr(rows)


def test_rolled_back_creation_is_never_logged_as_committed_success(notes,note_api,database,clock):
    source = create_source(notes,note_api)
    provider = Scripted(assistant(call("create_task",title="Submit the article",note_id=str(source.id))),TimeoutError("PrivateProviderSentinel"))
    with make_agent(database,provider,clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    rows = records(database)
    creation = next(row for row in rows if row["operation"] == "create_task")
    assert creation["outcome"] == "ROLLED_BACK" and json.loads(creation["entity_ids"]) == []
    assert rows[-1]["error_code"] == "PROVIDER_ERROR" and rows[-1]["processing_status"] == "RETRY_PENDING"
    assert "PrivateProviderSentinel" not in repr(rows)


def test_metadata_journal_failure_rolls_back_tasks_and_completion(notes,note_api,database,clock):
    source = create_source(notes,note_api)
    provider = Scripted(assistant(call("create_task",title="Submit the article",note_id=str(source.id))),assistant())
    with make_agent(database,provider,clock,enabled=True) as worker:
        with sqlite3.connect(database) as connection:
            connection.execute("CREATE TRIGGER fail_completion_audit BEFORE INSERT ON agent_records WHEN NEW.processing_status='COMPLETED' BEGIN SELECT RAISE(ABORT,'PrivateAuditSentinel'); END")
        before = snapshot(database)
        from notesandtasks.agent import AgentStorageError
        with pytest.raises(AgentStorageError) as error:
            worker.run_pending()
    assert "PrivateAuditSentinel" not in str(error.value)
    assert snapshot(database) == before and event_rows(database)[0][4] == "RUNNING"


def test_untrusted_unknown_tool_name_is_not_persisted_as_private_text(notes,note_api,database,clock):
    create_source(notes,note_api)
    with make_agent(database,Scripted(assistant(call("PrivateToolSentinel",PrivateFieldSentinel="secret"))),clock,enabled=True) as worker:
        result = worker.run_pending().events[0]
    rows = records(database)
    assert result.error["code"] == "POLICY_DENIED" and "Sentinel" not in repr(rows)
    assert any(row["operation"] == "<unknown>" and row["policy_decision"] == "DENY" for row in rows)
