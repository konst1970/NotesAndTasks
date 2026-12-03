"""CLI contracts through actual non-interactive processes and independent SQL state."""

from datetime import datetime, timezone
import json
import os
import sqlite3
import subprocess
import sys
from uuid import UUID

import pytest

from tests.test_tasks import api, clock, database, service, f1, f2, snapshot


def invoke(database, *arguments, json_output=True, global_options=()):
    environment = dict(os.environ)
    environment.pop("DISPLAY", None)
    environment.pop("WAYLAND_DISPLAY", None)
    command = [sys.executable, "-m", "notesandtasks", "--db", str(database),
               "--timezone", "Europe/Kyiv"]
    if json_output:
        command.append("--json")
    return subprocess.run([*command, *map(str, global_options), *map(str, arguments)], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=15, env=environment)


def success(process):
    assert process.returncode == 0, process.stderr + process.stdout
    assert process.stderr == ""
    envelope = json.loads(process.stdout)
    assert set(envelope) == {"ok", "result"}
    assert envelope["ok"] is True
    return envelope["result"]


def test_help_documents_top_level_configuration_without_creating_database(database):
    """TC-I01: usable help, no display/model/input or data store required."""
    process = subprocess.run([sys.executable, "-m", "notesandtasks", "--help"],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
    assert process.returncode == 0, process.stderr
    assert process.stderr == ""
    for term in ("--db", "--timezone", "--json", "note", "task"):
        assert term in process.stdout
    assert not database.exists()


@pytest.mark.parametrize("json_output", [False, True], ids=["human", "JSON"])
def test_create_note_is_persisted_and_readable(database, json_output):
    """TC-COV-CLI-01 / TC-I01: Unicode data and observable stored defaults."""
    process = invoke(database, "note", "create", "--title", "План статті", "--content", "Огляд літератури",
                     "--tag", " research ", json_output=json_output)
    assert process.returncode == 0, process.stderr + process.stdout
    assert process.stderr == ""
    with sqlite3.connect(database) as connection:
        rows = connection.execute("SELECT * FROM notes").fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert UUID(row[0])
    assert row[1:4] == ("План статті", "Огляд літератури", '["research"]')
    assert datetime.fromisoformat(row[4]).utcoffset().total_seconds() == 0
    assert row[4] == row[5] and row[6] == 0
    if json_output:
        result = success(process)
        assert result == {"id": row[0], "title": row[1], "content": row[2], "tags": ["research"],
                          "created_at": row[4], "updated_at": row[5], "archived": False}
    else:
        assert row[0] in process.stdout
        assert "План статті" in process.stdout
        assert "Огляд літератури" in process.stdout
        assert "research" in process.stdout


def test_domain_rejection_has_json_error_and_no_note(database):
    process = invoke(database, "note", "create", "--title", " \t")
    assert process.returncode == 2
    assert process.stderr == ""
    result = json.loads(process.stdout)
    assert result["ok"] is False
    assert result["error"]["code"] == "INVALID_ARGUMENT"
    assert "title" in result["error"]["message"]
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 0


@pytest.mark.parametrize("case", [
    "update-title", "update-content", "update-tags", "clear-tags", "get", "list", "list-all",
    "search", "search-tag", "search-percent", "search-underscore", "search-archive", "search-absent",
    "tag-add", "tag-duplicate", "tag-remove", "archive", "restore", "delete",
], ids=lambda case: "TC-COV-CLI-note-" + case)
def test_note_commands_have_exact_domain_effects(database, f1, f2, case):
    before = snapshot(database)
    commands = {
        "update-title": ("update", f1[0], "--title", " Updated title "),
        "update-content": ("update", f1[0], "--content", ""),
        "update-tags": ("update", f1[0], "--tag", " NEW ", "--tag", "new"),
        "clear-tags": ("update", f1[0], "--clear-tags"),
        "get": ("get", f1[1]), "list": ("list",), "list-all": ("list", "--include-archived"),
        "search": ("search", "REVIEW"), "search-tag": ("search", "review", "--tag", "RESEARCH"),
        "search-percent": ("search", "%"), "search-underscore": ("search", "_"),
        "search-archive": ("search", "АРХІВ", "--include-archived"), "search-absent": ("search", "no such note"),
        "tag-add": ("tag-add", f1[0], " new "), "tag-duplicate": ("tag-add", f1[0], " WORK "),
        "tag-remove": ("tag-remove", f1[0], " WORK "),
        "archive": ("archive", f1[0]), "restore": ("restore", f1[2]), "delete": ("delete", f1[0]),
    }
    result = success(invoke(database, "note", *commands[case]))
    after = snapshot(database)
    if case == "get":
        assert result["id"] == str(f1[1])
        assert result["title"] == "Meeting notes"
        assert result["content"] == "Review budget; call supplier."
        assert result["tags"] == ["work"]
        assert after == before
    elif case.startswith("list") or case.startswith("search"):
        expected = {"list": [0, 1, 3, 4], "list-all": list(range(5)), "search": [0, 1],
                    "search-tag": [0], "search-percent": [4], "search-underscore": [4],
                    "search-archive": [2], "search-absent": []}[case]
        assert [row["id"] for row in result] == [str(f1[i]) for i in expected]
        assert after == before
    elif case == "delete":
        assert result == {"id": str(f1[0])}
        assert after["notes"] == before["notes"][1:]
        for index, (old, new) in enumerate(zip(before["tasks"], after["tasks"], strict=True)):
            if index < 3:
                assert new[:8] == (old[0], None, *old[2:8])
                assert datetime.fromisoformat(new[8]).utcoffset().total_seconds() == 0
                assert new[8] != old[8] and new[9] == old[9]
            else:
                assert new == old
    else:
        index = 2 if case == "restore" else 0
        assert after["tasks"] == before["tasks"]
        old, new = before["notes"][index], after["notes"][index]
        assert after["notes"][:index] == before["notes"][:index]
        assert after["notes"][index + 1:] == before["notes"][index + 1:]
        assert new[0] == old[0] and new[4] == old[4]
        assert datetime.fromisoformat(new[5]).utcoffset().total_seconds() == 0
        assert new[5] != old[5]
        expected_title = "Updated title" if case == "update-title" else old[1]
        expected_content = "" if case == "update-content" else old[2]
        expected_tags = {"update-tags": ["new"], "clear-tags": [], "tag-add": ["new", "research", "work"],
                         "tag-remove": ["research"]}.get(case, json.loads(old[3]))
        expected_archive = 1 if case == "archive" else 0 if case == "restore" else old[6]
        assert new[1:4] == (expected_title, expected_content, json.dumps(expected_tags))
        assert new[6] == expected_archive
        assert result["id"] == new[0]
        assert result["title"] == new[1] and result["content"] == new[2]
        assert result["tags"] == expected_tags and result["archived"] == bool(expected_archive)
        assert result["created_at"] == new[4] and result["updated_at"] == new[5]


@pytest.mark.parametrize("action", ["get", "update", "delete", "tag-add", "tag-remove", "archive", "restore"])
def test_unknown_note_commands_are_explicit_and_atomic(database, f1, f2, action):
    before = snapshot(database)
    extra = {"update": ("--title", "Changed"), "tag-add": ("work",), "tag-remove": ("work",)}.get(action, ())
    process = invoke(database, "note", action, UUID(int=999), *extra)
    assert process.returncode == 3, process.stdout + process.stderr
    assert process.stderr == ""
    response = json.loads(process.stdout)
    assert response["ok"] is False
    assert response["error"]["code"] == "NOT_FOUND"
    assert "note not found" in response["error"]["message"]
    assert snapshot(database) == before


@pytest.mark.parametrize("arguments", [
    ("update", "--title", " "), ("update", "--tag", " "),
    ("tag-add", ""), ("tag-remove", " "),
])
def test_invalid_note_mutations_are_rejected(database, f1, f2, arguments):
    before = snapshot(database)
    action, *tail = arguments
    process = invoke(database, "note", action, f1[0], *tail)
    assert process.returncode == 2
    assert json.loads(process.stdout)["error"]["code"] == "INVALID_ARGUMENT"
    assert snapshot(database) == before
    with sqlite3.connect(database) as connection:
        expected = {"update": "update_note", "tag-add": "add_tag", "tag-remove": "remove_tag"}[action]
        assert connection.execute("SELECT operation, outcome FROM audit_records").fetchall() == [(expected, "FAILURE")]


@pytest.mark.parametrize("full", [False, True], ids=["TC-COV-CLI-09-defaults", "TC-COV-CLI-09-full"])
def test_task_creation_uses_core_fields_and_defaults(database, f1, f2, full):
    before = snapshot(database)
    extra = ("--description", "Підготувати огляд", "--priority", "HIGH", "--due-date", "2026-12-15",
             "--note-id", f1[0]) if full else ()
    result = success(invoke(database, "task", "create", "--title", " Write report ", *extra))
    after = snapshot(database)
    assert after["notes"] == before["notes"]
    assert len(after["tasks"]) == 8
    assert [row for row in after["tasks"] if row[0] != result["id"]] == before["tasks"]
    row = next(row for row in after["tasks"] if row[0] == result["id"])
    assert UUID(result["id"])
    assert row[1:7] == (str(f1[0]) if full else None, "Write report", "Підготувати огляд" if full else "",
                        "HIGH" if full else "MEDIUM", "TODO", "2026-12-15" if full else None)
    assert row[7] == row[8] and row[9] is None
    assert datetime.fromisoformat(row[7]).utcoffset().total_seconds() == 0
    assert result == dict(zip(("id", "note_id", "title", "description", "priority", "status", "due_date",
                               "created_at", "updated_at", "completed_at"), row, strict=True))


@pytest.mark.parametrize("case", ["update-title", "update-description", "update-both", "get", "delete",
    "list", "list-status", "list-priority", "list-range", "list-intersection", "list-exact-date", "search", "search-absent"],
    ids=lambda case: "TC-COV-CLI-task-" + case)
def test_task_crud_and_queries_have_exact_effects(database, f1, f2, case):
    before = snapshot(database)
    commands = {
        "update-title": ("update", f2[0], "--title", " Updated title "),
        "update-description": ("update", f2[6], "--description", ""),
        "update-both": ("update", f2[0], "--title", "Title", "--description", "Огляд літератури"),
        "get": ("get", f2[1]), "delete": ("delete", f2[0]), "list": ("list",),
        "list-status": ("list", "--status", "TODO"), "list-priority": ("list", "--priority", "HIGH"),
        "list-range": ("list", "--due-from", "2026-12-09", "--due-to", "2026-12-11"),
        "list-intersection": ("list", "--status", "TODO", "--priority", "HIGH"),
        "list-exact-date": ("list", "--due-from", "2026-12-10", "--due-to", "2026-12-10"),
        "search": ("search", "REVIEW"), "search-absent": ("search", "no such task"),
    }
    result = success(invoke(database, "task", *commands[case]))
    after = snapshot(database)
    assert after["notes"] == before["notes"]
    if case.startswith("list") or case.startswith("search"):
        positions = {"list": list(range(7)), "list-status": [0, 4, 6], "list-priority": [0, 5],
                     "list-range": [0, 1, 6], "list-intersection": [0], "list-exact-date": [1],
                     "search": [0, 5, 6], "search-absent": []}[case]
        assert [task["id"] for task in result] == [str(f2[i]) for i in positions]
        assert after == before
    elif case == "get":
        assert result["id"] == str(f2[1])
        assert result["note_id"] == str(f1[0])
        assert result["title"] == "Prepare results"
        assert result["priority"] == "MEDIUM" and result["status"] == "IN_PROGRESS"
        assert result["due_date"] == "2026-12-10" and result["completed_at"] is None
        assert after == before
    elif case == "delete":
        assert result == {"id": str(f2[0])}
        assert after["tasks"] == before["tasks"][1:]
    else:
        index = 6 if case == "update-description" else 0
        for i, (old, new) in enumerate(zip(before["tasks"], after["tasks"], strict=True)):
            if i != index:
                assert old == new
            else:
                assert new[:2] == old[:2] and new[4:8] == old[4:8] and new[9] == old[9]
                assert new[2:4] == {"update-title": ("Updated title", ""), "update-description": ("Submit report", ""),
                                   "update-both": ("Title", "Огляд літератури")}[case]
                assert new[8] != old[8]
                assert datetime.fromisoformat(new[8]).utcoffset().total_seconds() == 0
                assert result["id"] == new[0] and result["title"] == new[2] and result["description"] == new[3]
                assert result["created_at"] == new[7] and result["updated_at"] == new[8]


@pytest.mark.parametrize("action", ["get", "update", "delete"])
def test_unknown_tasks_are_explicit_and_atomic(database, f2, action):
    before = snapshot(database)
    extra = ("--title", "Changed") if action == "update" else ()
    process = invoke(database, "task", action, UUID(int=999), *extra)
    assert process.returncode == 3
    assert process.stderr == ""
    response = json.loads(process.stdout)
    assert response["ok"] is False and response["error"]["code"] == "NOT_FOUND"
    assert "task not found" in response["error"]["message"]
    assert snapshot(database) == before


@pytest.mark.parametrize("action", ["create", "update"])
def test_invalid_task_title_reaches_shared_validation(database, f2, action):
    before = snapshot(database)
    arguments = (f2[0],) if action == "update" else ()
    process = invoke(database, "task", action, *arguments, "--title", " ")
    assert process.returncode == 2
    assert json.loads(process.stdout)["error"]["code"] == "INVALID_ARGUMENT"
    assert snapshot(database) == before
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT configuration, operation, outcome FROM audit_records").fetchall() == [
            ("CLI", action + "_task", "FAILURE")]


def test_task_search_handles_unicode_and_literal_wildcards(database):
    task = success(invoke(database, "task", "create", "--title", "План статті 100%", "--description", "Огляд A_B"))
    for query in ("ПЛАН", "ОГЛЯД", "%", "_"):
        results = success(invoke(database, "task", "search", query))
        assert [result["id"] for result in results] == [task["id"]]


@pytest.mark.parametrize("case", ["priority-low", "priority-high", "due-set", "due-clear", "status-done",
    "link", "relink", "unlink", "update-all", "update-clear-due"], ids=lambda case: "TC-COV-CLI-task-" + case)
def test_task_setters_and_links_have_exact_effects(database, f1, f2, case):
    before = snapshot(database)
    commands = {
        "priority-low": ("priority", f2[0], "LOW"), "priority-high": ("priority", f2[0], "HIGH"),
        "due-set": ("due-date", f2[4], "--date", "2026-12-15"), "due-clear": ("due-date", f2[0], "--clear"),
        "status-done": ("status", f2[0], "DONE"), "link": ("link", f2[4], f1[0]),
        "relink": ("link", f2[0], f1[1]), "unlink": ("unlink", f2[0]),
        "update-all": ("update", f2[0], "--priority", "LOW", "--due-date", "2026-12-15", "--status", "DONE"),
        "update-clear-due": ("update", f2[0], "--clear-due-date"),
    }
    result = success(invoke(database, "task", *commands[case]))
    after = snapshot(database)
    assert after["notes"] == before["notes"]
    index = 4 if case in ("due-set", "link") else 0
    for i, (old, new) in enumerate(zip(before["tasks"], after["tasks"], strict=True)):
        if i != index:
            assert new == old
        else:
            expected = list(old)
            changes = {"priority-low": {4: "LOW"}, "priority-high": {4: "HIGH"},
                "due-set": {6: "2026-12-15"}, "due-clear": {6: None}, "status-done": {5: "DONE", 9: new[8]},
                "link": {1: str(f1[0])}, "relink": {1: str(f1[1])}, "unlink": {1: None},
                "update-all": {4: "LOW", 5: "DONE", 6: "2026-12-15", 9: new[8]}, "update-clear-due": {6: None}}[case]
            for field, value in changes.items():
                expected[field] = value
            expected[8] = new[8]
            assert new == tuple(expected)
            assert new[8] != old[8]
            assert datetime.fromisoformat(new[8]).utcoffset().total_seconds() == 0
            assert result == dict(zip(("id", "note_id", "title", "description", "priority", "status", "due_date",
                                       "created_at", "updated_at", "completed_at"), new, strict=True))


def test_cli_status_sequence_preserves_completion_rules(database, f2):
    for status in ("IN_PROGRESS", "DONE", "DONE", "TODO", "CANCELLED"):
        before = snapshot(database)
        result = success(invoke(database, "task", "status", f2[0], status))
        old, new = before["tasks"][0], snapshot(database)["tasks"][0]
        assert new[5] == status and result["status"] == status
        expected_completion = old[9] if status == old[5] == "DONE" else new[8] if status == "DONE" else None
        assert result["completed_at"] == new[9] == expected_completion
        assert new[:5] == old[:5] and new[6:8] == old[6:8]


@pytest.mark.parametrize("action, value", [("for-note", "N1"), ("for-note", "N4"),
    ("overdue", "2026-12-10"), ("overdue", "2026-12-11"), ("summary", "2026-12-10")])
def test_linked_overdue_and_summary_queries_are_read_only(database, f1, f2, action, value):
    before = snapshot(database)
    arguments = (f1[0] if value == "N1" else f1[3],) if action == "for-note" else ("--reference-date", value)
    result = success(invoke(database, "task", action, *arguments))
    if action == "summary":
        assert result == {"by_status": {"TODO": 3, "IN_PROGRESS": 2, "DONE": 1, "CANCELLED": 1},
                          "by_priority": {"LOW": 2, "MEDIUM": 3, "HIGH": 2}, "overdue": 2}
    else:
        positions = ([0, 1, 2] if value == "N1" else [] if value == "N4"
                     else [0, 5] if value == "2026-12-10" else [0, 1, 5])
        assert [task["id"] for task in result] == [str(f2[i]) for i in positions]
    assert snapshot(database) == before


def test_empty_summary_and_human_summary(database):
    result = success(invoke(database, "task", "summary", "--reference-date", "2026-12-10"))
    assert result == {"by_status": {"TODO": 0, "IN_PROGRESS": 0, "DONE": 0, "CANCELLED": 0},
                      "by_priority": {"LOW": 0, "MEDIUM": 0, "HIGH": 0}, "overdue": 0}
    process = invoke(database, "task", "summary", "--reference-date", "2026-12-10", json_output=False)
    assert process.returncode == 0 and process.stderr == ""
    assert "TODO: 0" in process.stdout and "overdue: 0" in process.stdout


@pytest.mark.parametrize("case", ["priority", "due-date", "status", "link", "unlink", "for-note", "create-source"])
def test_missing_task_or_note_endpoints_fail_without_mutations(database, f1, f2, case):
    before = snapshot(database)
    unknown = UUID(int=999)
    commands = {"priority": ("priority", unknown, "LOW"), "due-date": ("due-date", unknown, "--clear"),
                "status": ("status", unknown, "DONE"), "link": ("link", f2[0], unknown),
                "unlink": ("unlink", unknown), "for-note": ("for-note", unknown),
                "create-source": ("create", "--title", "Orphan", "--note-id", unknown)}
    process = invoke(database, "task", *commands[case])
    assert process.returncode == 3, process.stdout + process.stderr
    response = json.loads(process.stdout)
    assert response["ok"] is False and response["error"]["code"] == "NOT_FOUND"
    assert snapshot(database) == before
