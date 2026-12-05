"""All 24 A5/A6 contracts on independent copies, checked against core and SQL."""

from datetime import date
import json
from uuid import UUID

import pytest
pytest.importorskip("mcp")

from tests.agent_comparison import copies, run_agent, normalized_event, audit_oracle, ledger
from tests.test_agent_equivalence import READS
from tests.test_agent_workflows import create_source
from tests.test_chatbot import assistant, call
from tests.test_chatbot_equivalence import IDS, cases
from tests.test_cli_equivalence import plain, normalized_result, normalized_state
from tests.test_events import note_api, notes, event_rows
from tests.test_tasks import api, clock, database, service, f1, f2, snapshot


@pytest.mark.parametrize("index", range(24), ids=["TC-COV-AGENT_MCP-" + value for value in IDS])
def test_all_contracts_match_a5_and_independent_core_without_bypassing_policy(notes, note_api, api, database, tmp_path, clock, f1, f2, index):
    source = create_source(notes, note_api)
    paths = copies(database, tmp_path)
    reference_notes = note_api.NotesService(paths["core"], clock=clock)
    reference_tasks = api.TasksService(paths["core"], calendar_timezone="Europe/Kyiv", clock=clock)
    name, arguments, direct = cases(reference_notes, reference_tasks, api, note_api, f1, f2)[index]
    allowed = name in READS or name == "create_task"
    try:
        if name == "create_task":
            arguments = dict(title="Review literature", priority="HIGH", due_date="2026-12-15", note_id=str(source.id))
            expected = plain(reference_tasks.create_task(api.CreateTask(title="Review literature", priority=api.Priority.HIGH,
                due_date=date(2026, 12, 15), note_id=source.id)))
        elif allowed:
            expected = plain(direct())
    finally:
        reference_notes.close()
        reference_tasks.close()
    before = snapshot(database)
    fixture_ids = {str(value) for value in (*f1, *f2, source.id)}
    observed, audits, schemas, effects = {}, {}, {}, {}
    for label in ("A5", "A6"):
        run, provider, schemas[label], effects[label] = run_agent(label, paths[label],
            [assistant(call(name, **arguments)), assistant(content="Invented report")], clock)
        result = run.events[0]
        assert run.status == "PROCESSED" and result.attempts == 1
        assert len(schemas[label]) == 24 and name in schemas[label]
        assert len(provider.requests[0][1]) == 25
        observed[label] = normalized_event(result, fixture_ids)
        audits[label] = audit_oracle(paths[label], label, result, fixture_ids)
        if allowed:
            assert result.status == "COMPLETED" and result.error is None
            actual = result.results[-1]["outcome"]
            assert actual["ok"] and normalized_result(actual["result"], fixture_ids) == normalized_result(expected, fixture_ids)
            assert normalized_state(snapshot(paths[label]), fixture_ids) == normalized_state(snapshot(paths["core"]), fixture_ids)
            assert snapshot(paths[label])["notes"] == before["notes"]
            original_tasks = {row[0]: row for row in before["tasks"]}
            assert all(row == original_tasks[row[0]] for row in snapshot(paths[label])["tasks"] if row[0] in original_tasks)
            assert len(snapshot(paths[label])["tasks"]) == len(before["tasks"]) + int(name == "create_task")
        else:
            assert result.status == "SKIPPED" and result.error["code"] == "POLICY_DENIED"
            assert snapshot(paths[label]) == before
            assert not any(row["tool"] == name for row in result.results)
        assert len(provider.requests) == (2 if allowed else 1)
        event_state = ledger(paths[label])
        assert event_state["events"][0]["status"] == result.status
        assert event_state["attempts"][0]["attempts"] == 1
    assert observed["A5"] == observed["A6"]
    assert audits["A5"] == audits["A6"]
    assert schemas["A5"] == schemas["A6"] and effects["A5"] == effects["A6"]
    wire = [json.loads(line) for line in paths["A6"].with_suffix(".chat.jsonl").read_text().splitlines()]
    assert any(row.get("kind") == "protocol_request" and row.get("tool") == name for row in wire)
    assert not paths["A5"].with_suffix(".chat.jsonl").exists()


@pytest.mark.parametrize("index", range(24), ids=["TC-COV-AGENT_MCP-" + value + "-negative" for value in IDS])
def test_invalid_contracts_have_equivalent_explicit_errors_and_unchanged_state(notes, note_api, database, tmp_path, clock, f1, f2, index):
    source = create_source(notes, note_api)
    n, t, unknown = str(f1[0]), str(f2[0]), str(UUID(int=999))
    invalid = [
        ("create_note", {"title": " "}), ("update_note", {"note_id": n, "title": " "}),
        ("delete_note", {"note_id": unknown}), ("get_note", {"note_id": unknown}),
        ("list_notes", {"include_archived": "yes"}), ("search_notes", {}),
        ("add_tag", {"note_id": n, "tag": " "}), ("remove_tag", {"note_id": n, "tag": " "}),
        ("archive_note", {"note_id": unknown}), ("restore_note", {"note_id": unknown}),
        ("create_task", {"title": " ", "note_id": str(source.id)}), ("update_task", {"task_id": t, "title": " "}),
        ("delete_task", {"task_id": unknown}), ("get_task", {"task_id": unknown}),
        ("list_tasks", {"due_from": "2026-12-11", "due_to": "2026-12-09"}), ("search_tasks", {}),
        ("set_priority", {"task_id": t, "priority": "URGENT"}), ("set_due_date", {"task_id": t, "due_date": "2026-02-30"}),
        ("set_status", {"task_id": t, "status": "BLOCKED"}), ("list_overdue", {"reference_date": "invalid"}),
        ("link_task", {"task_id": t, "note_id": unknown}), ("unlink_task", {"task_id": unknown}),
        ("tasks_for_note", {"note_id": unknown}), ("task_summary", {"reference_date": "invalid"}),
    ]
    name, arguments = invalid[index]
    permitted = name in READS or name == "create_task"
    expected_code = ("NOT_FOUND" if name in ("get_note", "get_task", "tasks_for_note") else "INVALID_ARGUMENT") if permitted else "POLICY_DENIED"
    expected_status = "FAILED" if permitted else "SKIPPED"
    paths, before = copies(database, tmp_path, ("A5", "A6")), snapshot(database)
    fixture_ids = {str(value) for value in (*f1, *f2, source.id)}
    observed, audits = {}, {}
    for label in ("A5", "A6"):
        run, provider, _, _ = run_agent(label, paths[label], [assistant(call(name, **arguments), content="Invented success")], clock)
        result = run.events[0]
        assert result.status == expected_status and result.error["code"] == expected_code
        assert "0 committed" in result.message and snapshot(paths[label]) == before
        assert len(provider.requests) == 1
        observed[label] = normalized_event(result, fixture_ids)
        audits[label] = audit_oracle(paths[label], label, result, fixture_ids)
        assert not any(row["operation"] == "create_task" and row["outcome"] == "SUCCESS" for row in ledger(paths[label])["audit"])
    assert observed["A5"] == observed["A6"] and audits["A5"] == audits["A6"]
    wire = paths["A6"].with_suffix(".chat.jsonl").read_text()
    assert any(row.get("kind") == "protocol_request" and row.get("tool") == name for row in map(json.loads, wire.splitlines()))
