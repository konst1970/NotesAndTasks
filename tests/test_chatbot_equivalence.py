"""Full CHAT operation matrix against direct core on separate fixture snapshots."""

from datetime import date
import importlib
import sqlite3
from uuid import UUID

import pytest

from tests.test_chatbot import bot_factory, Scripted, assistant, call
from tests.test_direct_tools import tools
from tests.test_tasks import api, clock, database, service, f1, f2, snapshot
from tests.test_cli_equivalence import plain, normalized_result, normalized_state


IDS=["01","02","03","04","05","06","07","07-remove","08","08-restore","09","10","11","12","13",
     "14","15","16","17","18","19","19-unlink","20","21"]


def cases(notes,tasks,api,notes_api,f1,f2):
    n,t=str(f1[0]),str(f2[0])
    return [
        ("create_note",{"title":"Synthetic","content":"Огляд","tags":[" Work ","work"]},
         lambda:notes.create_note(notes_api.CreateNote(title="Synthetic",content="Огляд",tags=[" Work ","work"]))),
        ("update_note",{"note_id":n,"title":"Changed","tags":[]},lambda:notes.update_note(f1[0],notes_api.UpdateNote(title="Changed",tags=[]))),
        ("delete_note",{"note_id":n},lambda:notes.delete_note(f1[0])),
        ("get_note",{"note_id":n},lambda:notes.get_note(f1[0])),
        ("list_notes",{"include_archived":True},lambda:notes.list_notes(include_archived=True)),
        ("search_notes",{"text":"REVIEW","tag":"research"},lambda:notes.search_notes("REVIEW",tag="research")),
        ("add_tag",{"note_id":n,"tag":" NEW "},lambda:notes.add_tag(f1[0]," NEW ")),
        ("remove_tag",{"note_id":n,"tag":"WORK"},lambda:notes.remove_tag(f1[0],"WORK")),
        ("archive_note",{"note_id":n},lambda:notes.archive_note(f1[0])),
        ("restore_note",{"note_id":str(f1[2])},lambda:notes.restore_note(f1[2])),
        ("create_task",{"title":"Synthetic","priority":"HIGH","due_date":"2026-12-15","note_id":n},
         lambda:tasks.create_task(api.CreateTask(title="Synthetic",priority=api.Priority.HIGH,due_date=date(2026,12,15),note_id=f1[0]))),
        ("update_task",{"task_id":t,"title":"Changed","description":"Огляд","status":"DONE"},
         lambda:tasks.update_task(f2[0],api.UpdateTask(title="Changed",description="Огляд",status=api.Status.DONE))),
        ("delete_task",{"task_id":t},lambda:tasks.delete_task(f2[0])),
        ("get_task",{"task_id":t},lambda:tasks.get_task(f2[0])),
        ("list_tasks",{"status":"TODO","priority":"HIGH","due_from":"2026-12-09","due_to":"2026-12-09"},
         lambda:tasks.list_tasks(status=api.Status.TODO,priority=api.Priority.HIGH,due_from=date(2026,12,9),due_to=date(2026,12,9))),
        ("search_tasks",{"query":"REVIEW"},lambda:tasks.search_tasks("REVIEW")),
        ("set_priority",{"task_id":t,"priority":"LOW"},lambda:tasks.set_priority(f2[0],api.Priority.LOW)),
        ("set_due_date",{"task_id":t,"due_date":None},lambda:tasks.set_due_date(f2[0],None)),
        ("set_status",{"task_id":t,"status":"DONE"},lambda:tasks.set_status(f2[0],api.Status.DONE)),
        ("list_overdue",{"reference_date":"2026-12-10"},lambda:tasks.list_overdue(date(2026,12,10))),
        ("link_task",{"task_id":t,"note_id":str(f1[1])},lambda:tasks.link_task(f2[0],f1[1])),
        ("unlink_task",{"task_id":t},lambda:tasks.unlink_task(f2[0])),
        ("tasks_for_note",{"note_id":n},lambda:tasks.tasks_for_note(f1[0])),
        ("task_summary",{"reference_date":"2026-12-10"},lambda:tasks.task_summary(date(2026,12,10))),
    ]


@pytest.mark.parametrize("index",range(24),ids=["TC-COV-CHAT-"+value for value in IDS])
def test_chat_calls_match_core_results_and_independent_state(bot_factory,database,tmp_path,api,clock,f1,f2,index):
    reference=tmp_path/"reference.sqlite3"
    with sqlite3.connect(database) as source,sqlite3.connect(reference) as target:
        source.backup(target)
    notes_api=importlib.import_module("notesandtasks.notes")
    notes=notes_api.NotesService(reference,clock=clock)
    tasks=api.TasksService(reference,calendar_timezone="Europe/Kyiv",clock=clock)
    name,arguments,direct=cases(notes,tasks,api,notes_api,f1,f2)[index]
    try:
        expected=plain(direct())
    finally:
        notes.close()
        tasks.close()
    bot,_=bot_factory(assistant(call(name,**arguments)),assistant(content="Unverified commentary"))
    before=snapshot(database)
    reply=bot.ask("Perform the synthetic application operation")
    if reply.status=="approval_required":
        assert snapshot(database)==before
        reply=bot.confirm(reply.proposal_id,approved=True)
    assert reply.status=="complete"
    assert "Unverified" not in reply.message
    ids={str(value) for value in (*f1,*f2)}
    assert normalized_result(reply.results[-1]["outcome"]["result"],ids)==normalized_result(expected,ids)
    assert normalized_state(snapshot(database),ids)==normalized_state(snapshot(reference),ids)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT configuration,operation,outcome FROM audit_records").fetchall()==[("CHAT",name,"SUCCESS")]


@pytest.mark.parametrize("index",range(24),ids=["TC-COV-CHAT-"+value+"-negative" for value in IDS])
def test_chat_negative_matrix_is_explicit_and_atomic(bot_factory,database,f1,f2,index):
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
    bot,_=bot_factory(assistant(call(name,**arguments)))
    before=snapshot(database)
    reply=bot.ask("Synthetic invalid operation")
    if reply.status=="approval_required":
        assert snapshot(database)==before
        reply=bot.confirm(reply.proposal_id,approved=True)
    assert reply.status=="error" and snapshot(database)==before
    assert reply.error is not None or reply.results[-1]["outcome"]["ok"] is False
