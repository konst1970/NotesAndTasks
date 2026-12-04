"""MCP host terminal, actual HTTP provider double and actual stdio MCP server."""

import json
import select
import sqlite3
import subprocess
import sys

import pytest
pytest.importorskip("mcp")

from tests.test_chatbot_terminal import server
from tests.test_chatbot import assistant, call
from tests.test_tasks import snapshot


def test_module_help_documents_configuration(tmp_path):
    result=subprocess.run([sys.executable,"-m","notesandtasks.mcp_host","--help"],capture_output=True,text=True,timeout=15)
    assert result.returncode==0 and result.stderr==""
    for term in ("--db","--timezone","--model","--trace","--protocol-trace","--mcp-timeout","--json"):
        assert term in result.stdout


def test_terminal_mutation_is_reviewed_before_execution(server,tmp_path):
    url,state=server
    state["responses"]=[assistant(call("create_note",title="План статті")),assistant(content="Invented success")]
    database=tmp_path/"terminal.sqlite3"
    process=subprocess.Popen([sys.executable,"-m","notesandtasks.mcp_host","--db",str(database),
        "--timezone","Europe/Kyiv","--model","synthetic:3b","--base-url",url,"--json"],
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
    try:
        process.stdin.write("Create a note\n")
        process.stdin.flush()
        assert select.select([process.stdout],[],[],15)[0]
        pending=json.loads(process.stdout.readline())
        assert pending["status"]=="approval_required" and snapshot(database)["notes"]==[]
        process.stdin.write("/approve "+pending["proposal_id"]+"\n/quit\n")
        process.stdin.flush()
        assert select.select([process.stdout],[],[],15)[0]
        done=json.loads(process.stdout.readline())
        assert done["status"]=="complete" and "Invented" not in done["message"]
        stdout,stderr=process.communicate(timeout=15)
        assert process.returncode==0 and stderr==""
        assert snapshot(database)["notes"][0][1]=="План статті"
        with sqlite3.connect(database) as connection:
            assert connection.execute("SELECT configuration FROM audit_records").fetchall() == [("MCP",)]
        wire = database.with_suffix(".mcp.chat.jsonl").read_text()
        assert any(row["method"] == "tools/call" and row["request_id"] is not None
                   for row in map(json.loads,wire.splitlines()))
        assert len(state["requests"][0]["tools"]) == 25
        trace=database.with_suffix(".mcp-host.chat.jsonl").read_text()
        assert "План статті" not in trace
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def test_terminal_eof_cancels_proposal_without_mutation(server,tmp_path):
    url,state=server
    state["responses"]=[assistant(call("create_note",title="Must not execute"))]
    database=tmp_path/"cancel.sqlite3"
    result=subprocess.run([sys.executable,"-m","notesandtasks.mcp_host","--db",str(database),
        "--timezone","Europe/Kyiv","--model","synthetic:3b","--base-url",url,"--json"],
        input="Create a note\n",capture_output=True,text=True,timeout=15)
    assert result.returncode==0 and result.stderr==""
    assert json.loads(result.stdout)["status"]=="approval_required"
    assert snapshot(database)["notes"]==[]


def test_human_terminal_reports_actual_read_result(server,tmp_path):
    url,state=server
    state["responses"]=[assistant(call("list_notes")),assistant(content="False prose")]
    database=tmp_path/"human.sqlite3"
    process=subprocess.run([sys.executable,"-m","notesandtasks.mcp_host","--db",str(database),
        "--timezone","Europe/Kyiv","--model","synthetic:3b","--base-url",url],
        input="List notes\n/quit\n",capture_output=True,text=True,timeout=15)
    assert process.returncode==0 and process.stderr==""
    assert "complete:" in process.stdout and "list_notes:" in process.stdout and "False prose" not in process.stdout
    assert snapshot(database)=={"notes":[],"tasks":[]}


@pytest.mark.parametrize("option,value",[("--timezone","Invalid/Zone"),("--base-url","https://example.com")])
def test_invalid_startup_configuration_is_explicit(tmp_path,option,value):
    database=tmp_path/"invalid.sqlite3"
    process=subprocess.run([sys.executable,"-m","notesandtasks.mcp_host","--db",str(database),
        "--timezone","Europe/Kyiv","--model","synthetic:3b",option,value],
        input="",capture_output=True,text=True,timeout=15)
    assert process.returncode==2 and "Invalid MCP host configuration" in process.stderr
    assert "Traceback" not in process.stderr and not database.exists()


def test_unavailable_database_has_explicit_startup_error(tmp_path):
    process=subprocess.run([sys.executable,"-m","notesandtasks.mcp_host","--db",str(tmp_path),
        "--timezone","Europe/Kyiv","--model","synthetic:3b"],
        input="",capture_output=True,text=True,timeout=15)
    assert process.returncode==1 and "storage" in process.stderr and "Traceback" not in process.stderr


def test_no_human_request_makes_no_provider_or_domain_call(server,tmp_path):
    url,state = server
    database = tmp_path/"idle.db"
    result = subprocess.run([sys.executable,"-m","notesandtasks.mcp_host","--db",str(database),
        "--timezone","Europe/Kyiv","--model","synthetic:3b","--base-url",url,"--json"],
        input="/quit\n",capture_output=True,text=True,timeout=15)
    assert result.returncode == 0 and result.stdout == "" and result.stderr == ""
    assert state["requests"] == []
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM audit_records").fetchone() == (0,)


@pytest.mark.parametrize("option,value", [("--mcp-timeout","0"),("--mcp-timeout","nan"),("--max-steps","0")])
def test_invalid_host_limits_rejected_before_database_creation(tmp_path,option,value):
    database = tmp_path/"invalid.db"
    result = subprocess.run([sys.executable,"-m","notesandtasks.mcp_host","--db",str(database),
        "--timezone","Europe/Kyiv","--model","synthetic:3b",option,value],
        input="",capture_output=True,text=True,timeout=15)
    assert result.returncode == 2 and "Invalid MCP host configuration" in result.stderr
    assert not database.exists()


def test_server_help_and_eof_reserve_stdout_for_protocol(tmp_path):
    help_result = subprocess.run([sys.executable,"-m","notesandtasks.mcp_server","--help"],
        capture_output=True,text=True,timeout=15)
    assert help_result.returncode == 0 and "stdio" in help_result.stdout
    result = subprocess.run([sys.executable,"-m","notesandtasks.mcp_server","--db",str(tmp_path/"server.db"),
        "--timezone","Europe/Kyiv"],input="",capture_output=True,text=True,timeout=15)
    assert result.returncode == 0 and result.stdout == "" and result.stderr == ""


def test_other_adapters_import_without_optional_sdk():
    script = """
import importlib.abc
import sys
class MissingSDK(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname.split('.')[0] in ('mcp','anyio','jsonschema'):
            raise ImportError('Synthetic absent optional SDK')
sys.meta_path.insert(0,MissingSDK())
import notesandtasks.cli, notesandtasks.gui, notesandtasks.chatbot
"""
    result = subprocess.run([sys.executable,"-c",script],capture_output=True,text=True,timeout=15)
    assert result.returncode == 0, result.stderr
