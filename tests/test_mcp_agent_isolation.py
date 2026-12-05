"""Built base-wheel runtime without site packages, including real Tk controls."""

from datetime import datetime, timezone
from email import message_from_bytes
import json
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess
import sys
from uuid import uuid4
import zipfile

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def base_package(tmp_path_factory):
    folder = tmp_path_factory.mktemp("base-wheel")
    configured = os.environ.get("NOTESANDTASKS_TEST_WHEEL")
    if configured:
        wheel = Path(configured).resolve()
        assert wheel.is_file()
    else:
        command = [sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "--no-index",
            "--wheel-dir", str(folder), str(ROOT)]
        logs = ROOT / "logs/tests"
        logs.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = logs / (stamp + "-base-wheel-" + uuid4().hex[:8] + ".log")
        with path.open("x") as output:
            output.write("command=" + shlex.join(command) + "\n")
            output.flush()
            process = subprocess.run(command, stdout=output, stderr=subprocess.STDOUT, timeout=60)
            output.write(f"\nexit_code={process.returncode}\n")
        assert process.returncode == 0, str(path)
        wheel, = folder.glob("*.whl")
    package = folder / "unpacked"
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(package)
    metadata, = package.glob("*.dist-info/METADATA")
    return package, message_from_bytes(metadata.read_bytes())


def isolated(base_package, *arguments, display=False, extra_paths=()):
    package, _ = base_package
    environment = dict(os.environ, PYTHONPATH=os.pathsep.join(str(path) for path in (package, *extra_paths)), PYTHONNOUSERSITE="1")
    if not display:
        environment.pop("DISPLAY", None)
        environment.pop("WAYLAND_DISPLAY", None)
    return subprocess.run([sys.executable, "-S", *arguments], input="", capture_output=True,
        text=True, env=environment, timeout=20)


@pytest.fixture(scope="session")
def tk_runtime(tmp_path_factory):
    """Supply only the installed Tk prerequisite, keeping all MCP extras absent."""
    tkinter = pytest.importorskip("tkinter", reason="GUI requires the Tk runtime")
    import _tkinter
    folder = tmp_path_factory.mktemp("tk-only")
    shutil.copytree(Path(tkinter.__file__).parent, folder / "tkinter", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(_tkinter.__file__, folder / Path(_tkinter.__file__).name)
    return folder


ABSENT = """
import importlib.util
assert all(importlib.util.find_spec(name) is None for name in ('mcp','anyio','jsonschema','pytest'))
"""


def test_base_wheel_has_no_mandatory_mcp_dependencies(base_package):
    package, metadata = base_package
    requirements = metadata.get_all("Requires-Dist", [])
    assert all("extra ==" in item for item in requirements)
    assert any(item.startswith("mcp") and 'extra == "mcp"' in item for item in requirements)
    result = isolated(base_package, "-c", ABSENT + "\nimport notesandtasks; print(notesandtasks.__file__)")
    assert result.returncode == 0 and result.stderr == "", result.stderr
    assert str(package) in result.stdout


def test_core_cli_from_base_wheel_creates_linked_data_without_optional_adapters(base_package, tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    common = ["-m", "notesandtasks", "--db", str(database), "--timezone", "Europe/Kyiv", "--json"]
    note = isolated(base_package, *common, "note", "create", "--title", "Synthetic wheel note")
    assert note.returncode == 0 and note.stderr == "", note.stderr
    identifier = json.loads(note.stdout)["result"]["id"]
    task = isolated(base_package, *common, "task", "create", "--title", "Synthetic wheel task", "--note-id", identifier)
    assert task.returncode == 0 and task.stderr == "", task.stderr
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT title FROM notes").fetchall() == [("Synthetic wheel note",)]
        assert connection.execute("SELECT note_id,title,priority,status FROM tasks").fetchall() == [(identifier, "Synthetic wheel task", "MEDIUM", "TODO")]


@pytest.mark.parametrize("adapter", ["A3", "A5"])
def test_direct_ai_from_base_wheel_uses_scripted_provider_without_mcp(base_package, tmp_path, adapter):
    database = tmp_path / "synthetic.sqlite3"
    script = ABSENT + """
import json, sys
from pathlib import Path
from notesandtasks.notes import NotesService, CreateNote
from notesandtasks.tasks import TasksService
from notesandtasks.direct_tools import DirectTools
database, adapter = sys.argv[1:]
notes = NotesService(database)
source = notes.create_note(CreateNote(title='Synthetic source', content='Submit the article.'))
tasks = TasksService(database, calendar_timezone='Europe/Kyiv')
class Scripted:
    calls = 0
    def complete(self, messages, tools):
        self.calls += 1
        return {'role':'assistant','content':'', 'tool_calls': ([{'function': {'name':'create_task',
            'arguments': {'title':'Submit the article','note_id':str(source.id)}}}] if self.calls == 1 else [])}
provider = Scripted()
if adapter == 'A3':
    from notesandtasks.chatbot import Chatbot
    bot = Chatbot(provider, DirectTools(notes,tasks), trace_path=Path(database).with_suffix('.chat.jsonl'))
    proposal = bot.ask('Create the supported linked task')
    assert proposal.status == 'approval_required'
    result = bot.confirm(proposal.proposal_id, approved=True)
    assert result.status == 'complete'
else:
    from notesandtasks.agent import Agent
    with Agent(database, calendar_timezone='Europe/Kyiv', provider=provider, enabled=True) as agent:
        result = agent.run_pending()
    assert result.events[0].status == 'COMPLETED'
assert provider.calls == 2
notes.close()
tasks.close()
print(json.dumps({'adapter':adapter, 'provider_calls':provider.calls}))
"""
    result = isolated(base_package, "-c", script, str(database), adapter)
    assert result.returncode == 0 and result.stderr == "", result.stderr
    assert json.loads(result.stdout)["provider_calls"] == 2
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT title,priority,status FROM tasks").fetchall() == [("Submit the article", "MEDIUM", "TODO")]
        assert connection.execute("SELECT configuration FROM audit_records WHERE operation='create_task'").fetchall() == [("CHAT" if adapter == "A3" else "AGENT",)]


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="Real isolated Tk controls require a display")
def test_real_gui_controls_from_base_wheel_need_no_mcp_or_llm(base_package, tk_runtime, tmp_path):
    database = tmp_path / "synthetic.sqlite3"
    script = ABSENT + """
import gc, sys, tkinter as tk
from notesandtasks.gui import App
from notesandtasks.notes import NotesService
from notesandtasks.tasks import TasksService
root = tk.Tk()
notes = NotesService(sys.argv[1])
tasks = TasksService(sys.argv[1], calendar_timezone='Europe/Kyiv')
app = App(root, notes, tasks)
root.update()
app.widgets['note.title'].insert(0, 'Synthetic isolated GUI')
app.widgets['note.create'].invoke()
root.update()
assert len(app.widgets['note.list'].get_children()) == 1
app.destroy()
del app
gc.collect()
root.update_idletasks()
root.destroy()
notes.close()
tasks.close()
"""
    result = isolated(base_package, "-c", script, str(database), display=True, extra_paths=(tk_runtime,))
    assert result.returncode == 0 and result.stderr == "", result.stderr
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT title FROM notes").fetchall() == [("Synthetic isolated GUI",)]
        assert connection.execute("SELECT configuration FROM audit_records WHERE operation='create_note'").fetchall() == [("GUI",)]


@pytest.mark.parametrize("mode", ["help", "disabled", "enabled"])
def test_a6_base_wheel_handles_absent_optional_dependencies_explicitly(base_package, tmp_path, mode):
    database = tmp_path / "absent.sqlite3"
    arguments = ["-m", "notesandtasks.mcp_agent"]
    if mode == "help":
        arguments += ["--help"]
    else:
        arguments += ["--db", str(database), "--timezone", "Europe/Kyiv", "--json"]
        if mode == "enabled":
            arguments += ["--enable", "--model", "synthetic:3b"]
    result = isolated(base_package, *arguments)
    assert result.returncode == (1 if mode == "enabled" else 0)
    if mode == "enabled":
        assert "MCP support is unavailable" in result.stderr and result.stdout == ""
    elif mode == "disabled":
        assert json.loads(result.stdout) == {"status": "DISABLED", "events": []} and result.stderr == ""
    else:
        assert "--mcp-timeout" in result.stdout and result.stderr == ""
    assert not database.exists() and "Traceback" not in result.stderr
