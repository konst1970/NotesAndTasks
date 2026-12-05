"""Shared backend contract over real direct and MCP execution boundaries."""

from contextlib import ExitStack, closing
import importlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from uuid import uuid4

import pytest

from notesandtasks.audit import OperationContext
from notesandtasks.direct_tools import DirectTools, ToolInputError
from notesandtasks.notes import NotesService
from notesandtasks.tasks import TasksService


@pytest.mark.parametrize("route", ["direct", "mcp"])
def test_existing_backends_obey_common_contract_without_lifecycle_methods(tmp_path, route):
    """TC-I06/EI-01: validation is non-mutating; calls preserve shared outcomes."""
    contract = importlib.import_module("notesandtasks.tool_backend").ToolBackend
    database = tmp_path / "synthetic.sqlite3"
    correlation = uuid4()
    with ExitStack() as stack:
        if route == "direct":
            notes = stack.enter_context(closing(NotesService(database)))
            tasks = stack.enter_context(closing(TasksService(database, calendar_timezone="Europe/Kyiv")))
            backend = DirectTools(notes, tasks)
        else:
            pytest.importorskip("mcp")
            from tests.test_mcp_tools import gateway
            backend = stack.enter_context(gateway(database, tmp_path / "protocol.chat.jsonl"))
        assert isinstance(backend, contract)
        assert len(backend.schemas()) == 24
        backend.schemas().clear()
        assert len(backend.schemas()) == 24
        assert backend.is_mutating("create_note")
        assert not backend.is_mutating("list_notes")
        backend.prepare("create_note", {"title": "Synthetic note"})
        with sqlite3.connect(database) as connection:
            assert connection.execute("SELECT count(*) FROM notes").fetchone() == (0,)
            assert connection.execute("SELECT count(*) FROM audit_records").fetchone() == (0,)
        configuration = "CHAT" if route == "direct" else "MCP"
        created = backend.execute("create_note", {"title": "Synthetic note"},
            context=OperationContext(configuration=configuration, correlation_id=correlation))
        assert created["ok"] is True and created["result"]["title"] == "Synthetic note"
        assert backend.execute("get_note", {"note_id": created["result"]["id"]}) == created
        assert backend.execute("list_notes", {}) == {"ok": True, "result": [created["result"]]}
        for name, arguments in (("create_task", {"title": "Bad", "priority": "URGENT"}),
                                ("create_note", {"title": "Bad", "extra": True})):
            with pytest.raises(ToolInputError):
                backend.prepare(name, arguments)
            rejected = backend.execute(name, arguments)
            assert rejected["ok"] is False and rejected["error"]["code"] == "INVALID_ARGUMENT"
        assert backend.execute("unknown", {})["error"]["code"] == "UNKNOWN_TOOL"
        json.dumps(created)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT title FROM notes").fetchall() == [("Synthetic note",)]
        assert connection.execute("SELECT count(*) FROM tasks").fetchone() == (0,)
        assert connection.execute("SELECT configuration,correlation_id FROM audit_records WHERE operation='create_note'").fetchall() == [(configuration, str(correlation))]


def test_backend_contract_import_needs_no_optional_adapter_dependencies():
    """TC-I10/TC-AM09 foundation: the structural contract is usable without MCP/Tk."""
    source = """
import importlib.abc
import sys
class BlockOptional(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'mcp', 'anyio', 'jsonschema', 'tkinter'}:
            raise ImportError('Optional adapter dependency must not be imported')
sys.meta_path.insert(0, BlockOptional())
from notesandtasks.tool_backend import ToolBackend
assert ToolBackend.__name__ == 'ToolBackend'
"""
    process = subprocess.run([sys.executable, "-c", source], cwd=Path(__file__).parents[1],
                             text=True, capture_output=True, timeout=10)
    assert process.returncode == 0, process.stderr
