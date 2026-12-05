"""Independent fixture copies and metadata oracles for direct/MCP agent comparisons."""

from copy import deepcopy
from datetime import datetime
import json
import sqlite3
from uuid import UUID

from notesandtasks.agent import Agent
from notesandtasks.mcp_agent import MCPAgent
from tests.test_chatbot import Scripted
from tests.test_cli_equivalence import plain, normalized_result
from tests.test_tasks import snapshot


def copies(database, directory, labels=("A5", "A6", "core")):
    paths = {}
    before = snapshot(database)
    for label in labels:
        path = directory / (label + ".sqlite3")
        assert path != database and not path.exists()
        with sqlite3.connect(database) as origin, sqlite3.connect(path) as target:
            origin.backup(target)
        assert snapshot(path) == before
        paths[label] = path
    return paths


def run_agent(label, database, responses, clock, *, event_id=None, **options):
    provider = Scripted(*deepcopy(responses))
    common = dict(calendar_timezone="Europe/Kyiv", provider=provider, enabled=True, **options)
    worker = (Agent(database, clock=clock, **common) if label == "A5" else
              MCPAgent(database, trace_path=database.with_suffix(".chat.jsonl"), **common))
    with worker:
        result = worker.run_pending(event_id=event_id)
        schemas = worker.tools.schemas()
        contracts = {row["function"]["name"]: row["function"]["parameters"] for row in schemas}
        effects = {name: worker.tools.is_mutating(name) for name in contracts}
    return result, provider, contracts, effects


def normalized_event(result, fixture_ids):
    assert UUID(result.event_id) and UUID(result.correlation_id)
    assert type(result.attempts) is int and result.attempts >= 0
    value = plain(result)
    assert "Invented" not in result.message
    return dict(status=result.status, attempts=result.attempts,
        results=normalized_result(value["results"], fixture_ids),
        error=result.error["code"] if result.error else None,
        proposal=normalized_result(value["proposal"], fixture_ids))


def ledger(database):
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        return {
            "events": [dict(row) for row in connection.execute("SELECT * FROM events ORDER BY created_at,id")],
            "attempts": [dict(row) for row in connection.execute("SELECT * FROM agent_state ORDER BY event_id")],
            "journal": [dict(row) for row in connection.execute("SELECT * FROM agent_records ORDER BY rowid")],
            "audit": [dict(row) for row in connection.execute("SELECT * FROM audit_records ORDER BY rowid")
                      if row["configuration"] in ("AGENT", "AGENT_MCP")],
        }


def audit_oracle(database, label, result, fixture_ids):
    """Validate linkage/privacy first; normalize only generated metadata for comparison."""
    evidence = ledger(database)
    journal = [row for row in evidence["journal"] if row["correlation_id"] == result.correlation_id]
    assert journal and journal[0]["operation"] == journal[-1]["operation"] == "event"
    assert journal[-1]["processing_status"] == result.status
    normalized = []
    for kind, rows in (("journal", journal), ("audit", evidence["audit"])):
        for row in rows:
            if row["correlation_id"] != result.correlation_id:
                continue
            assert UUID(row["id"])
            assert datetime.fromisoformat(row["timestamp"]).utcoffset().total_seconds() == 0
            assert row["configuration"] == ("AGENT" if label == "A5" else "AGENT_MCP")
            if kind == "journal":
                assert row["event_id"] == result.event_id
            else:
                assert json.loads(row["event_ids"]) == [result.event_id]
            entities = json.loads(row["entity_ids"])
            assert all(UUID(identity) for identity in entities)
            if row["operation"] == "create_task" and row["outcome"] == "ROLLED_BACK":
                assert entities == []
            stripped = {key: value for key, value in row.items()
                        if key not in ("id", "timestamp", "configuration", "correlation_id")}
            stripped["entity_ids"] = sorted(identity if identity in fixture_ids else "<generated-id>" for identity in entities)
            normalized.append((kind, stripped))
    assert all(secret not in repr(evidence["journal"] + evidence["audit"])
               for secret in ("PrivateContentSentinel", "PrivateProviderSentinel", "PrivateToolSentinel", "PrivateFieldSentinel", "Submit the article"))
    if label == "A6":
        raw = database.with_suffix(".chat.jsonl").read_text()
        assert all(secret not in raw for secret in ("PrivateContentSentinel", "PrivateProviderSentinel", "PrivateToolSentinel", "PrivateFieldSentinel", "Submit the article", '"token"'))
        records = [json.loads(line) for line in raw.splitlines()]
        assert all(row["configuration"] == "AGENT_MCP" for row in records)
        assert any(row.get("event_id") == result.event_id and row.get("attempt") == result.attempts
                   and row.get("correlation_id") == result.correlation_id for row in records)
    return normalized
