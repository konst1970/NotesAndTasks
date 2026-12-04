"""Task JSON tools, including nulls and wire conversion errors."""

import pytest
from uuid import UUID

from tests.test_direct_tools import tools, result
from tests.test_tasks import api, clock, database, service, f1, f2, snapshot


def test_create_task_defaults_and_full_fields(tools, database, f1):
    first = result(tools.execute("create_task", {"title": "First"}))
    assert first["priority"] == "MEDIUM" and first["status"] == "TODO"
    assert first["due_date"] is first["note_id"] is first["completed_at"] is None
    second = result(tools.execute("create_task", {"title": "План", "description": "Огляд", "priority": "HIGH",
                                                "due_date": "2026-12-15", "note_id": str(f1[0])}))
    assert second["due_date"] == "2026-12-15" and second["note_id"] == str(f1[0])
    assert second["description"] == "Огляд"


@pytest.mark.parametrize("name,tail", [
    ("get_task", {}), ("update_task", {"title": "Changed", "description": "", "status": "DONE"}),
    ("delete_task", {}), ("set_priority", {"priority": "LOW"}),
    ("set_due_date", {"due_date": None}), ("set_status", {"status": "DONE"}),
    ("link_task", {"note_id": str(UUID(int=2))}), ("unlink_task", {}),
])
def test_addressed_task_tools(tools, database, f1, f2, name, tail):
    before = snapshot(database)
    output = result(tools.execute(name, {"task_id": str(f2[0]), **tail}))
    after = snapshot(database)
    assert after["notes"] == before["notes"] and output["id"] == str(f2[0])
    if name == "get_task":
        assert output["title"] == "Review literature" and after == before
    elif name == "delete_task":
        assert after["tasks"] == before["tasks"][1:]
    else:
        assert after["tasks"][1:] == before["tasks"][1:]
        assert output["created_at"] == before["tasks"][0][7]
        for key, expected in tail.items():
            assert output[key] == expected
        if name == "unlink_task":
            assert output["note_id"] is None
        if tail.get("status") == "DONE":
            assert output["completed_at"] == output["updated_at"]


@pytest.mark.parametrize("name,args,expected", [
    ("list_tasks", {}, [101,102,103,104,105,106,107]),
    ("list_tasks", {"status": "TODO", "priority": "HIGH", "due_from": "2026-12-09", "due_to": "2026-12-09"}, [101]),
    ("search_tasks", {"query": "REVIEW"}, [101,106,107]),
    ("list_overdue", {"reference_date": "2026-12-10"}, [101,106]),
    ("tasks_for_note", {"note_id": str(UUID(int=1))}, [101,102,103]),
])
def test_task_queries(tools, database, f2, name, args, expected):
    before = snapshot(database)
    assert [item["id"] for item in result(tools.execute(name, args))] == [str(UUID(int=value)) for value in expected]
    assert snapshot(database) == before


def test_summary_and_schemas(tools, f2):
    assert result(tools.execute("task_summary", {"reference_date": "2026-12-10"})) == {
        "by_status": {"TODO":3,"IN_PROGRESS":2,"DONE":1,"CANCELLED":1},
        "by_priority": {"LOW":2,"MEDIUM":3,"HIGH":2},"overdue":2}
    schemas = {item["function"]["name"]: item["function"]["parameters"] for item in tools.schemas()}
    assert len(schemas) == 24
    assert schemas["set_priority"]["properties"]["priority"]["enum"] == ["LOW","MEDIUM","HIGH"]
    assert schemas["set_due_date"]["properties"]["due_date"]["type"] == ["string","null"]


def test_creation_schemas_document_actual_core_defaults(tools):
    schemas={item["function"]["name"]:item["function"]["parameters"] for item in tools.schemas()}
    assert schemas["create_task"]["properties"]["priority"]["default"]=="MEDIUM"
    assert schemas["create_task"]["properties"]["due_date"]["default"] is None
    assert schemas["create_note"]["properties"]["tags"]["default"]==[]
    assert "default" not in schemas["create_note"]["properties"]["title"]
    assert "default" not in schemas["update_task"]["properties"]["priority"]


@pytest.mark.parametrize("name,args", [
    ("create_task", {"title":" "}), ("create_task", {"title":"Valid","priority":"URGENT"}),
    ("create_task", {"title":"Valid","due_date":"2026-02-30"}),
    ("create_task", {"title":"Valid","due_date":"20261210"}),
    ("create_task", {"title":"Valid","note_id":str(UUID(int=999))}),
    ("set_status", {"task_id":str(UUID(int=101)),"status":"BLOCKED"}),
    ("set_due_date", {"task_id":str(UUID(int=101)),"due_date":False}),
    ("link_task", {"task_id":str(UUID(int=101)),"note_id":str(UUID(int=999))}),
    ("tasks_for_note", {"note_id":str(UUID(int=999))}),
    ("list_tasks", {"due_from":"2026-12-11","due_to":"2026-12-09"}),
    ("get_task", {"task_id":str(UUID(int=999))}),
])
def test_invalid_task_tools_are_atomic(tools, database, f2, name, args):
    before = snapshot(database)
    output = tools.execute(name,args)
    assert output["ok"] is False and output["error"]["code"] in ("INVALID_ARGUMENT","NOT_FOUND")
    assert snapshot(database) == before
