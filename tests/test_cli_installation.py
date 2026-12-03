"""Installed entry point and discoverable help, using only synthetic local data."""

from importlib.metadata import distribution
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from tests.test_cli import invoke, success


def test_installed_console_entry_executes_shared_service(tmp_path):
    entries = distribution("notesandtasks").entry_points
    assert any(entry.group == "console_scripts" and entry.name == "notesandtasks"
               and entry.value == "notesandtasks.cli:main" for entry in entries)
    executable = Path(sys.executable).with_name("notesandtasks")
    assert executable.is_file()
    database = tmp_path / "console.sqlite3"
    process = subprocess.run(
        [str(executable), "--db", str(database), "--timezone", "Europe/Kyiv", "--json",
         "note", "create", "--title", "Console entry"],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
    result = success(process)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT id, title FROM notes").fetchall() == [(result["id"], "Console entry")]
        assert connection.execute("SELECT configuration, operation, outcome FROM audit_records").fetchall() == [
            ("CLI", "create_note", "SUCCESS")]


@pytest.mark.parametrize("entity,action", [
    *(('note', action) for action in ("create", "update", "get", "delete", "list", "search",
                                    "tag-add", "tag-remove", "archive", "restore")),
    *(('task', action) for action in ("create", "update", "get", "delete", "list", "search",
                                    "priority", "status", "due-date", "link", "unlink", "for-note",
                                    "overdue", "summary")),
])
def test_every_action_has_help_without_creating_storage(tmp_path, entity, action):
    database = tmp_path / "help-must-not-create.sqlite3"
    process = invoke(database, entity, action, "--help")
    assert process.returncode == 0 and process.stderr == ""
    assert "usage: notesandtasks" in process.stdout
    assert f"{entity} {action}" in process.stdout
    assert "--help" in process.stdout
    assert not database.exists()


@pytest.mark.parametrize("action,values", [
    ("create", ("LOW", "MEDIUM", "HIGH")),
    ("update", ("LOW", "MEDIUM", "HIGH", "TODO", "IN_PROGRESS", "DONE", "CANCELLED")),
    ("list", ("LOW", "MEDIUM", "HIGH", "TODO", "IN_PROGRESS", "DONE", "CANCELLED")),
    ("priority", ("LOW", "MEDIUM", "HIGH")),
    ("status", ("TODO", "IN_PROGRESS", "DONE", "CANCELLED")),
])
def test_task_help_advertises_accepted_enum_values(tmp_path, action, values):
    process = invoke(tmp_path / "help.sqlite3", "task", action, "--help")
    assert process.returncode == 0 and process.stderr == ""
    for value in values:
        assert value in process.stdout
