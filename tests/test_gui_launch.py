"""GUI launcher checks that do not need a display or personal storage."""

import os
import subprocess
import sys

import pytest

pytest.importorskip("tkinter", reason="GUI launcher checks require Tkinter")


def invoke(*arguments):
    environment = dict(os.environ)
    environment.pop("DISPLAY", None)
    environment.pop("WAYLAND_DISPLAY", None)
    return subprocess.run([sys.executable, "-m", "notesandtasks.gui", *arguments],
                          capture_output=True, text=True, timeout=15, env=environment)


def test_gui_help_describes_explicit_configuration():
    result = invoke("--help")
    assert result.returncode == 0
    assert "--db" in result.stdout and "--timezone" in result.stdout


def test_gui_no_display_fails_explicitly_without_creating_database(tmp_path):
    database = tmp_path / "must-not-create.sqlite3"
    result = invoke("--db", str(database), "--timezone", "Europe/Kyiv")
    assert result.returncode == 1 and "display" in result.stderr.lower()
    assert "Traceback" not in result.stderr
    assert not database.exists()
