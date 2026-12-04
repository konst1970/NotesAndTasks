"""All 24 shared contracts available; authorized outcomes versus independent core."""

import importlib
import sqlite3
from uuid import UUID

import pytest

from tests.test_agent import make_agent
from tests.test_agent_workflows import create_source
from tests.test_chatbot import Scripted, assistant, call
from tests.test_chatbot_equivalence import IDS, cases
from tests.test_events import note_api, notes
from tests.test_tasks import api, clock, database, service, f1, f2, snapshot
from tests.test_cli_equivalence import plain, normalized_result, normalized_state


READS = {"get_note","list_notes","search_notes","get_task","list_tasks","search_tasks",
         "tasks_for_note","list_overdue","task_summary"}


@pytest.mark.parametrize("index",range(24),ids=["TC-COV-AGENT-"+value for value in IDS])
def test_full_boundary_and_authorized_equivalence(notes,note_api,api,database,tmp_path,clock,f1,f2,index):
    source=create_source(notes,note_api)
    reference=tmp_path/"reference.db"
    with sqlite3.connect(database) as origin,sqlite3.connect(reference) as target:
        origin.backup(target)
    reference_notes=note_api.NotesService(reference,clock=clock)
    reference_tasks=api.TasksService(reference,calendar_timezone="Europe/Kyiv",clock=clock)
    name,arguments,direct=cases(reference_notes,reference_tasks,api,note_api,f1,f2)[index]
    allowed=name in READS or name=="create_task"
    try:
        if name=="create_task":
            from datetime import date
            arguments=dict(title="Review literature",priority="HIGH",due_date="2026-12-15",note_id=str(source.id))
            expected=plain(reference_tasks.create_task(api.CreateTask(title="Review literature",priority=api.Priority.HIGH,
                due_date=date(2026,12,15),note_id=source.id)))
        elif allowed:
            expected=plain(direct())
    finally:
        reference_notes.close()
        reference_tasks.close()
    before=snapshot(database)
    provider=Scripted(assistant(call(name,**arguments)),assistant())
    with make_agent(database,provider,clock,enabled=True) as worker:
        schemas={schema["function"]["name"] for schema in worker.tools.schemas()}
        assert len(schemas)==24 and name in schemas
        result=worker.run_pending().events[0]
    if allowed:
        assert result.status=="COMPLETED"
        ids={str(value) for value in (*f1,*f2,source.id)}
        assert normalized_result(result.results[-1]["outcome"]["result"],ids)==normalized_result(expected,ids)
        assert normalized_state(snapshot(database),ids)==normalized_state(snapshot(reference),ids)
    else:
        assert result.status=="SKIPPED" and result.error["code"]=="POLICY_DENIED"
        assert snapshot(database)==before
        # Forbidden shared operations are discovered, never executed by bypassing policy.
        assert not any(item["tool"]==name for item in result.results)


@pytest.mark.parametrize("index",range(24),ids=["TC-COV-AGENT-"+value+"-negative" for value in IDS])
def test_full_negative_boundary_preserves_domain(notes,note_api,database,clock,f1,f2,index):
    source=create_source(notes,note_api)
    n,t,unknown=str(f1[0]),str(f2[0]),str(UUID(int=999))
    invalid=[
        ("create_note",{"title":" "}), ("update_note",{"note_id":n,"title":" "}),
        ("delete_note",{"note_id":unknown}), ("get_note",{"note_id":unknown}),
        ("list_notes",{"include_archived":"yes"}), ("search_notes",{}),
        ("add_tag",{"note_id":n,"tag":" "}), ("remove_tag",{"note_id":n,"tag":" "}),
        ("archive_note",{"note_id":unknown}), ("restore_note",{"note_id":unknown}),
        ("create_task",{"title":" "}), ("update_task",{"task_id":t,"title":" "}),
        ("delete_task",{"task_id":unknown}), ("get_task",{"task_id":unknown}),
        ("list_tasks",{"due_from":"2026-12-11","due_to":"2026-12-09"}), ("search_tasks",{}),
        ("set_priority",{"task_id":t,"priority":"URGENT"}), ("set_due_date",{"task_id":t,"due_date":"2026-02-30"}),
        ("set_status",{"task_id":t,"status":"BLOCKED"}), ("list_overdue",{"reference_date":"invalid"}),
        ("link_task",{"task_id":t,"note_id":unknown}), ("unlink_task",{"task_id":unknown}),
        ("tasks_for_note",{"note_id":unknown}), ("task_summary",{"reference_date":"invalid"}),
    ]
    name,arguments=invalid[index]
    if name=="create_task":
        arguments["note_id"]=str(source.id)
    before=snapshot(database)
    with make_agent(database,Scripted(assistant(call(name,**arguments))),clock,enabled=True) as worker:
        result=worker.run_pending().events[0]
    assert result.status in ("FAILED","SKIPPED") and result.error
    assert snapshot(database)==before
