"""Actual headless agent process, local HTTP provider double and persistent events."""

import json
import os
import sqlite3
import subprocess
import sys

import pytest

from tests.test_chatbot_terminal import server
from tests.test_chatbot import assistant
from tests.test_agent_workflows import extraction
from tests.test_chatbot_workflows import F3
from tests.test_tasks import snapshot


def command(database, *options):
    return [sys.executable,"-m","notesandtasks.agent","--db",str(database),"--timezone","Europe/Kyiv",*options]


def seed(database):
    from notesandtasks.notes import NotesService,CreateNote
    notes=NotesService(database)
    try:
        return notes.create_note(CreateNote(title="Article preparation",content=F3))
    finally:
        notes.close()


def test_agent_help_documents_explicit_enable_and_limits():
    result=subprocess.run([sys.executable,"-m","notesandtasks.agent","--help"],capture_output=True,text=True,timeout=15)
    assert result.returncode==0 and result.stderr==""
    for name in ("--db","--timezone","--enable","--dry-run","--max-attempts","--max-steps","--model","--event-id","--json"):
        assert name in result.stdout


def test_disabled_cli_needs_neither_model_nor_display_and_preserves_events(tmp_path):
    database=tmp_path/"disabled.db"
    seed(database)
    before=snapshot(database)
    result=subprocess.run(command(database,"--json"),input="",capture_output=True,text=True,timeout=15)
    assert result.returncode==0 and json.loads(result.stdout)["status"]=="DISABLED" and result.stderr==""
    assert snapshot(database)==before
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT status FROM events").fetchall()==[("PENDING",)]


def test_actual_headless_agent_process_creates_tasks_then_replay_is_idle(server,tmp_path):
    url,state=server
    database=tmp_path/"headless.db"
    note=seed(database)
    state["responses"]=[extraction(note.id),assistant(content="Invented report")]
    environment={key:value for key,value in os.environ.items() if key not in ("DISPLAY","WAYLAND_DISPLAY")}
    result=subprocess.run(command(database,"--enable","--model","synthetic:3b","--base-url",url,"--json"),
                          input="",capture_output=True,text=True,timeout=20,env=environment)
    assert result.returncode==0 and result.stderr=="",result.stderr
    reply=json.loads(result.stdout)
    assert reply["events"][0]["status"]=="COMPLETED" and "Invented report" not in reply["events"][0]["message"]
    assert len(snapshot(database)["tasks"])==3
    assert len(state["requests"])==2 and len(state["requests"][0]["tools"])==25
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT DISTINCT configuration FROM audit_records WHERE operation='create_task'").fetchall()==[("AGENT",)]
    before=snapshot(database)
    replay=subprocess.run(command(database,"--enable","--model","synthetic:3b","--base-url",url,"--json"),
                          input="",capture_output=True,text=True,timeout=20,env=environment)
    assert replay.returncode==0 and json.loads(replay.stdout)["events"]==[]
    assert len(state["requests"])==2 and snapshot(database)==before


def test_human_preview_and_later_live_process_use_same_event(server,tmp_path):
    url,state=server
    database=tmp_path/"preview.db"
    note=seed(database)
    state["responses"]=[extraction(note.id),assistant(),extraction(note.id),assistant()]
    preview=subprocess.run(command(database,"--enable","--dry-run","--model","synthetic:3b","--base-url",url),
        input="",capture_output=True,text=True,timeout=20)
    assert preview.returncode==0 and "DRY_RUN" in preview.stdout and "Review literature" in preview.stdout
    assert snapshot(database)["tasks"]==[]
    live=subprocess.run(command(database,"--enable","--model","synthetic:3b","--base-url",url,"--json"),
        input="",capture_output=True,text=True,timeout=20)
    assert live.returncode==0 and json.loads(live.stdout)["events"][0]["attempts"]==1
    assert len(snapshot(database)["tasks"])==3


@pytest.mark.parametrize("options", [
    ["--enable"], ["--max-attempts","0"], ["--max-steps","0"], ["--timezone","Invalid/Zone"],
    ["--enable","--model","synthetic:3b","--base-url","https://example.com"],
    ["--enable","--model","synthetic:3b","--timeout","nan"], ["--event-id","invalid"],
])
def test_bad_agent_configuration_is_explicit_before_storage(tmp_path,options):
    database=tmp_path/"must-not-exist.db"
    result=subprocess.run(command(database,*options),input="",capture_output=True,text=True,timeout=15)
    assert result.returncode==2 and result.stderr and "Traceback" not in result.stderr
    assert not database.exists()


def test_unavailable_database_is_sanitized_operational_failure(tmp_path):
    result=subprocess.run(command(tmp_path,"--enable","--model","synthetic:3b"),input="",capture_output=True,text=True,timeout=15)
    assert result.returncode==1 and "storage" in result.stderr.lower() and "Traceback" not in result.stderr


def test_agent_import_has_no_gui_or_mcp_dependency():
    script="""
import importlib.abc,sys
class Blocked(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path,target=None):
        if fullname.split('.')[0] in ('mcp','anyio','jsonschema','tkinter'):
            raise ImportError('Synthetic unavailable adapter dependency')
sys.meta_path.insert(0,Blocked())
import notesandtasks.agent
"""
    result=subprocess.run([sys.executable,"-c",script],capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr
