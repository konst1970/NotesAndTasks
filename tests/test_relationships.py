"""Relationship contracts using the exact independent F1/F2 fixture builders."""

from datetime import timedelta
import sqlite3
from uuid import UUID

import pytest

from tests.test_tasks import api, clock, database, service, f1, f2
from tests.test_tasks import assert_only_task_fields_changed, snapshot


def test_link_relink_unlink(api, service, database, clock, f1, f2):
    """TC-R01: owner-approved replacement; one source at most; timestamps advance."""
    for note_id in (f1[0], f1[1], None):
        before = snapshot(database)
        clock.instant += timedelta(minutes=1)
        task = (service.link_task(f2[4], note_id) if note_id is not None
                else service.unlink_task(f2[4]))
        after = snapshot(database)
        assert task.id == f2[4]
        assert task.note_id == note_id
        assert task.updated_at == clock.instant
        assert after["tasks"][4][1] == (str(note_id) if note_id else None)
        assert after["tasks"][4][8] == clock.instant.isoformat()
        assert_only_task_fields_changed(before, after, f2[4], {1, 8})
        assert service.get_task(f2[4]) == task
        with sqlite3.connect(database) as connection:
            assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("unknown_task, unknown_note", [(True, False), (False, True), (True, True)])
def test_unknown_relationship_endpoint_is_atomic(service, database, f1, f2, unknown_task, unknown_note):
    """TC-R02: reject unknown endpoints without losing the previous relationship."""
    before = snapshot(database)
    with pytest.raises(LookupError, match="not found"):
        service.link_task(UUID(int=999) if unknown_task else f2[0],
                          UUID(int=998) if unknown_note else f1[1])
    assert snapshot(database) == before


def test_unknown_unlink_is_atomic(service, database, f2):
    before = snapshot(database)
    with pytest.raises(LookupError, match="task not found"):
        service.unlink_task(UUID(int=999))
    assert snapshot(database) == before


@pytest.mark.parametrize("note_index, positions", [(0, [0, 1, 2]), (3, [])],
                         ids=["TC-R03-N1", "TC-R03-N4-empty"])
def test_tasks_for_note_are_read_only(service, database, f1, f2, note_index, positions):
    before = snapshot(database)
    tasks = service.tasks_for_note(f1[note_index])
    assert [task.id for task in tasks] == [f2[i] for i in positions]
    assert snapshot(database) == before


def test_tasks_for_unknown_note_is_not_found(service, database, f2):
    before = snapshot(database)
    with pytest.raises(LookupError, match="note not found"):
        service.tasks_for_note(UUID(int=999))
    assert snapshot(database) == before


@pytest.mark.parametrize("value", [None, "not-a-uuid", 42])
@pytest.mark.parametrize("operation", ["link-task-id", "link-note-id", "unlink", "tasks-for-note"])
def test_relationship_inputs_are_typed(service, database, f1, f2, value, operation):
    before = snapshot(database)
    with pytest.raises(ValueError, match="(?:task_id|note_id)"):
        if operation == "link-task-id":
            service.link_task(value, f1[0])
        elif operation == "link-note-id":
            service.link_task(f2[0], value)
        elif operation == "unlink":
            service.unlink_task(value)
        else:
            service.tasks_for_note(value)
    assert snapshot(database) == before
