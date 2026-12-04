"""Actual local HTTP and terminal processes; no live model or personal data."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import os
import select
import subprocess
import sys
import threading

import pytest

from tests.test_chatbot import assistant, call
from tests.test_tasks import snapshot


@pytest.fixture
def server():
    state={"requests":[],"responses":[],"redirect":False,"trap":0,"remote":False}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def respond(self,value):
            data=json.dumps(value,ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):
            if self.path=="/trap":
                state["trap"]+=1
            entry={"name":"synthetic:3b","details":{"format":"gguf"}}
            if state["remote"]:
                entry["remote_model"]="cloud-model"
            self.respond({"models":[entry]})
        def do_POST(self):
            payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["requests"].append(payload)
            if state["redirect"]:
                self.send_response(302)
                self.send_header("Location","/trap")
                self.end_headers()
            else:
                self.respond({"message":state["responses"].pop(0),"done":True})
    http=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread=threading.Thread(target=http.serve_forever,daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{http.server_port}",state
    http.shutdown()
    http.server_close()
    thread.join(timeout=5)


def test_actual_http_preserves_unicode_and_ignores_proxy(server,monkeypatch):
    url,state=server
    state["responses"]=[assistant(call("list_notes"))]
    monkeypatch.setenv("HTTP_PROXY","http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy","http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY","")
    monkeypatch.setenv("no_proxy","")
    provider=importlib.import_module("notesandtasks.providers").OllamaProvider("synthetic:3b",base_url=url)
    response=provider.complete([{"role":"user","content":"План статті"}],[])
    assert response["tool_calls"][0]["function"]["name"]=="list_notes"
    assert state["requests"][0]["messages"][0]["content"]=="План статті"


def test_http_redirect_is_rejected_without_following(server):
    url,state=server
    state["redirect"]=True
    module=importlib.import_module("notesandtasks.providers")
    with pytest.raises(module.ProviderError):
        module.OllamaProvider("synthetic:3b",base_url=url).complete([],[])
    assert state["trap"]==0


def test_cloud_alias_sends_no_prompt_over_actual_http(server):
    url,state=server
    state["remote"]=True
    module=importlib.import_module("notesandtasks.providers")
    with pytest.raises(module.ProviderError):
        module.OllamaProvider("synthetic:3b",base_url=url).complete([{"role":"user","content":"Private"}],[])
    assert state["requests"]==[]


def test_module_help_documents_configuration(tmp_path):
    result=subprocess.run([sys.executable,"-m","notesandtasks.chatbot","--help"],capture_output=True,text=True,timeout=15)
    assert result.returncode==0 and result.stderr==""
    for term in ("--db","--timezone","--model","--trace","--json"):
        assert term in result.stdout


def test_terminal_mutation_is_reviewed_before_execution(server,tmp_path):
    url,state=server
    state["responses"]=[assistant(call("create_note",title="План статті")),assistant(content="Invented success")]
    database=tmp_path/"terminal.sqlite3"
    process=subprocess.Popen([sys.executable,"-m","notesandtasks.chatbot","--db",str(database),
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
        trace=database.with_suffix(".chat.jsonl").read_text()
        assert "План статті" not in trace
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def test_terminal_eof_cancels_proposal_without_mutation(server,tmp_path):
    url,state=server
    state["responses"]=[assistant(call("create_note",title="Must not execute"))]
    database=tmp_path/"cancel.sqlite3"
    result=subprocess.run([sys.executable,"-m","notesandtasks.chatbot","--db",str(database),
        "--timezone","Europe/Kyiv","--model","synthetic:3b","--base-url",url,"--json"],
        input="Create a note\n",capture_output=True,text=True,timeout=15)
    assert result.returncode==0 and result.stderr==""
    assert json.loads(result.stdout)["status"]=="approval_required"
    assert snapshot(database)["notes"]==[]


def test_human_terminal_reports_actual_read_result(server,tmp_path):
    url,state=server
    state["responses"]=[assistant(call("list_notes")),assistant(content="False prose")]
    database=tmp_path/"human.sqlite3"
    process=subprocess.run([sys.executable,"-m","notesandtasks.chatbot","--db",str(database),
        "--timezone","Europe/Kyiv","--model","synthetic:3b","--base-url",url],
        input="List notes\n/quit\n",capture_output=True,text=True,timeout=15)
    assert process.returncode==0 and process.stderr==""
    assert "complete:" in process.stdout and "list_notes:" in process.stdout and "False prose" not in process.stdout
    assert snapshot(database)=={"notes":[],"tasks":[]}


@pytest.mark.parametrize("option,value",[("--timezone","Invalid/Zone"),("--base-url","https://example.com")])
def test_invalid_startup_configuration_is_explicit(tmp_path,option,value):
    database=tmp_path/"invalid.sqlite3"
    process=subprocess.run([sys.executable,"-m","notesandtasks.chatbot","--db",str(database),
        "--timezone","Europe/Kyiv","--model","synthetic:3b",option,value],
        input="",capture_output=True,text=True,timeout=15)
    assert process.returncode==2 and "Invalid Chatbot configuration" in process.stderr
    assert "Traceback" not in process.stderr and not database.exists()


def test_unavailable_database_has_explicit_startup_error(tmp_path):
    process=subprocess.run([sys.executable,"-m","notesandtasks.chatbot","--db",str(tmp_path),
        "--timezone","Europe/Kyiv","--model","synthetic:3b"],
        input="",capture_output=True,text=True,timeout=15)
    assert process.returncode==1 and "storage" in process.stderr and "Traceback" not in process.stderr
