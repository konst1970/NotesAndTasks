"""Typed direct-tool contracts on synthetic SQLite state, independently inspected."""

import importlib
import json
import sqlite3
from uuid import UUID

import pytest

from tests.test_tasks import api, clock, database, service, f1, f2, snapshot


@pytest.fixture
def tools(database, service, clock):
    notes = importlib.import_module("notesandtasks.notes").NotesService(database, clock=clock)
    module = importlib.import_module("notesandtasks.direct_tools")
    yield module.DirectTools(notes, service)
    notes.close()


def result(response):
    assert response["ok"] is True, response
    assert set(response) == {"ok", "result"}
    json.dumps(response)
    return response["result"]


def test_create_note_defaults_and_full_fields(tools, database):
    first = result(tools.execute("create_note", {"title": " First "}))
    second = result(tools.execute("create_note", {"title": "План", "content": "Огляд", "tags": [" Work ", "work"]}))
    assert UUID(first["id"]) and first["id"] != second["id"]
    assert first["title"] == "First" and first["content"] == "" and first["tags"] == []
    assert first["archived"] is False
    assert second["tags"] == ["work"] and second["content"] == "Огляд"
    assert len(snapshot(database)["notes"]) == 2


@pytest.mark.parametrize("name,arguments,code", [
    ("create_note", {}, "INVALID_ARGUMENT"), ("create_note", {"title": " "}, "INVALID_ARGUMENT"),
    ("create_note", {"title": "Valid", "unexpected": True}, "INVALID_ARGUMENT"),
    ("create_note", {"title": "Valid", "tags": "work"}, "INVALID_ARGUMENT"),
    ("get_note", {"note_id": "bad"}, "INVALID_ARGUMENT"),
    ("get_note", {"note_id": str(UUID(int=999))}, "NOT_FOUND"),
    ("list_notes", {"include_archived": "false"}, "INVALID_ARGUMENT"),
    ("__getattribute__", {}, "UNKNOWN_TOOL"),
    ("create_note", {"title": "Valid", "configuration": "core"}, "INVALID_ARGUMENT"),
])
def test_note_tool_rejections_are_explicit_and_atomic(tools, database, f2, name, arguments, code):
    before = snapshot(database)
    response = tools.execute(name, arguments)
    assert response["ok"] is False and response["error"]["code"] == code
    assert response["error"]["message"]
    assert snapshot(database) == before


@pytest.mark.parametrize("name,tail", [
    ("get_note", {}), ("update_note", {"title": "Changed", "content": ""}),
    ("add_tag", {"tag": " NEW "}), ("remove_tag", {"tag": "WORK"}),
    ("archive_note", {}), ("restore_note", {}), ("delete_note", {}),
])
def test_addressed_note_tools_use_shared_service(tools, database, f1, f2, name, tail):
    before = snapshot(database)
    response = result(tools.execute(name, {"note_id": str(f1[0]), **tail}))
    after = snapshot(database)
    assert response["id"] == str(f1[0])
    if name == "get_note":
        assert response["content"] == "Review literature and prepare results." and after == before
    elif name == "delete_note":
        assert after["notes"] == before["notes"][1:]
        assert len(after["tasks"]) == 7 and all(row[1] is None for row in after["tasks"][:3])
    else:
        assert after["notes"][1:] == before["notes"][1:] and after["tasks"] == before["tasks"]
        if name == "update_note":
            assert response["title"] == "Changed" and response["content"] == "" and response["tags"] == ["research", "work"]
        if name == "add_tag":
            assert response["tags"] == ["new", "research", "work"]
        if name == "remove_tag":
            assert response["tags"] == ["research"]
        if name in ("archive_note", "restore_note"):
            assert response["archived"] is (name == "archive_note")
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT configuration, operation, outcome FROM audit_records").fetchall() == [("CHAT", name, "SUCCESS")]


def test_note_queries_and_schema_are_typed(tools, f1):
    assert [row["id"] for row in result(tools.execute("list_notes", {}))] == [str(f1[i]) for i in (0,1,3,4)]
    assert [row["id"] for row in result(tools.execute("search_notes", {"text": "REVIEW", "tag": "research"}))] == [str(f1[0])]
    schemas = {item["function"]["name"]: item["function"]["parameters"] for item in tools.schemas()}
    assert schemas["create_note"]["required"] == ["title"]
    assert schemas["create_note"]["additionalProperties"] is False
    assert schemas["get_note"]["properties"]["note_id"]["format"] == "uuid"
