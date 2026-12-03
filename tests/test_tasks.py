"""Stage 3 task contracts using synthetic data and independent SQL snapshots."""

from dataclasses import dataclass, FrozenInstanceError
from datetime import date, datetime, timedelta, timezone
import importlib
import sqlite3
from uuid import UUID

import pytest


@dataclass
class FixedClock:
    instant: datetime = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)

    def __call__(self):
        return self.instant


@pytest.fixture
def api():
    return importlib.import_module("notesandtasks.tasks")


@pytest.fixture
def clock():
    return FixedClock()


@pytest.fixture
def database(tmp_path):
    return tmp_path / "tasks.sqlite3"


@pytest.fixture
def service(api, database, clock):
    instance = api.TasksService(database, clock=clock, calendar_timezone="Europe/Kyiv")
    yield instance
    instance.close()


def snapshot(database):
    """Capture every domain field directly, without the application's queries."""
    with sqlite3.connect(database) as connection:
        return {
            "notes": connection.execute("SELECT * FROM notes ORDER BY id").fetchall(),
            "tasks": connection.execute(
                "SELECT id, note_id, title, description, priority, status, due_date, "
                "created_at, updated_at, completed_at FROM tasks ORDER BY id"
            ).fetchall(),
        }


@pytest.fixture
def f1(service, database):
    """TEST_SPEC F1 with stable synthetic UUIDs; seeded independently."""
    records = [
        ("Research plan", "Review literature and prepare results.", '["research", "work"]', 0),
        ("Meeting notes", "Review budget; call supplier.", '["work"]', 0),
        ("Архів", "Старий план дослідження", '["research"]', 1),
        ("План статті", "Підготувати огляд літератури", '["research"]', 0),
        ("Literal 100%", "A_B and 100%", '["literal"]', 0),
    ]
    ids = [UUID(int=i) for i in range(1, 6)]
    with sqlite3.connect(database) as connection:
        for i, (title, content, tags, archived) in enumerate(records):
            stamp = datetime(2026, 12, 1, i, tzinfo=timezone.utc).isoformat()
            connection.execute("INSERT INTO notes VALUES (?, ?, ?, ?, ?, ?, ?)",
                               (str(ids[i]), title, content, tags, stamp, stamp, archived))
    return ids


@pytest.fixture
def f2(service, database, f1):
    """Exact TEST_SPEC F2 including its note links and independent summary counts."""
    rows = [
        ("Review literature", "HIGH", "TODO", "2026-12-09", f1[0]),
        ("Prepare results", "MEDIUM", "IN_PROGRESS", "2026-12-10", f1[0]),
        ("Send article", "LOW", "DONE", "2026-12-08", f1[0]),
        ("Call supplier", "MEDIUM", "CANCELLED", "2026-12-08", f1[1]),
        ("Buy paper", "LOW", "TODO", None, None),
        ("Review budget", "HIGH", "IN_PROGRESS", "2026-12-08", f1[1]),
        ("Submit report", "MEDIUM", "TODO", "2026-12-11", None),
    ]
    ids = [UUID(int=i) for i in range(101, 108)]
    with sqlite3.connect(database) as connection:
        for i, (title, priority, status, due, source) in enumerate(rows):
            stamp = datetime(2026, 12, 1, i, tzinfo=timezone.utc).isoformat()
            completed = "2026-12-02T12:00:00+00:00" if status == "DONE" else None
            connection.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (str(ids[i]), str(source) if source else None, title,
                 "Review final draft" if i == 6 else "", priority, status, due,
                 stamp, stamp, completed),
            )
    return ids


def test_create_task_defaults(api, service, database, clock):
    """TC-T01, TC-D08-task: UUIDs, typed defaults, UTC timestamps and persisted fields."""
    first = service.create_task(api.CreateTask(title="Write report"))
    second = service.create_task(api.CreateTask(title="Another task"))
    assert isinstance(first.id, UUID)
    assert first.id != second.id
    assert first.title == "Write report"
    assert first.description == ""
    assert first.priority is api.Priority.MEDIUM
    assert first.status is api.Status.TODO
    assert first.note_id is first.due_date is first.completed_at is None
    assert first.created_at == first.updated_at == clock.instant
    assert first.created_at.utcoffset() == timedelta(0)
    state = snapshot(database)
    assert state["notes"] == []
    row = next(row for row in state["tasks"] if row[0] == str(first.id))
    assert row == (str(first.id), None, "Write report", "", "MEDIUM", "TODO", None,
                   clock.instant.isoformat(), clock.instant.isoformat(), None)


@pytest.mark.parametrize("priority", ["LOW", "MEDIUM", "HIGH"], ids=lambda value: "TC-T02-" + value)
def test_create_task_with_optional_fields(api, service, database, clock, f1, priority):
    before = snapshot(database)
    due = date(2026, 12, 15)
    task = service.create_task(api.CreateTask(
        title=" Write report ", description="Підготувати огляд", priority=api.Priority(priority),
        due_date=due, note_id=f1[0],
    ))
    assert task.title == "Write report"
    assert task.description == "Підготувати огляд"
    assert task.priority is api.Priority(priority)
    assert task.due_date == due
    assert task.note_id == f1[0]
    after = snapshot(database)
    assert after["notes"] == before["notes"]
    assert after["tasks"] == [(str(task.id), str(f1[0]), "Write report", "Підготувати огляд",
                                priority, "TODO", due.isoformat(), clock.instant.isoformat(),
                                clock.instant.isoformat(), None)]


@pytest.mark.parametrize(
    "fields, field",
    [({}, "title"), ({"title": ""}, "title"), ({"title": " \t"}, "title"),
     ({"title": None}, "title"), ({"title": 42}, "title"),
     ({"title": "Valid", "description": None}, "description"),
     ({"title": "Valid", "description": 42}, "description"),
     ({"title": "Valid", "priority": "URGENT"}, "priority"),
     ({"title": "Valid", "priority": None}, "priority"),
     ({"title": "Valid", "due_date": "2026-02-30"}, "due_date"),
     ({"title": "Valid", "due_date": datetime(2026, 12, 10)}, "due_date"),
     ({"title": "Valid", "note_id": "not-a-uuid"}, "note_id")],
    ids=["TC-T03-missing", "TC-T03-empty", "TC-T03-blank", "null-title", "title-type",
         "description-null", "description-type", "TC-T03-priority", "priority-null",
         "TC-T03-impossible-date", "date-only", "source-id-type"],
)
def test_invalid_creation_is_atomic(api, service, database, f1, fields, field):
    before = snapshot(database)
    with pytest.raises(ValueError, match=field):
        service.create_task(api.CreateTask(**fields))
    assert snapshot(database) == before


def test_unknown_source_note_rejects_creation(api, service, database, f1):
    """TC-T03-source: explicit not-found without orphan tasks or unrelated changes."""
    before = snapshot(database)
    with pytest.raises(LookupError, match="note not found"):
        service.create_task(api.CreateTask(title="Orphan", note_id=UUID(int=999)))
    assert snapshot(database) == before


def test_creation_uses_utc_clock(api, service, database, clock):
    clock.instant = datetime(2026, 12, 10, 14, tzinfo=timezone(timedelta(hours=2)))
    task = service.create_task(api.CreateTask(title="Clock test"))
    assert task.created_at.utcoffset() == timedelta(0)
    assert datetime.fromisoformat(snapshot(database)["tasks"][0][7]).utcoffset() == timedelta(0)
    before = snapshot(database)
    clock.instant = datetime(2026, 12, 10)
    with pytest.raises(ValueError, match="clock"):
        service.create_task(api.CreateTask(title="Naive clock"))
    assert snapshot(database) == before


def test_retrieve_task_is_read_only(api, service, database, f1, f2):
    """TC-T06 / FR-12: full matching task record; no mutations."""
    before = snapshot(database)
    task = service.get_task(f2[1])
    assert task.id == f2[1]
    assert task.note_id == f1[0]
    assert task.title == "Prepare results"
    assert task.description == ""
    assert task.priority is api.Priority.MEDIUM
    assert task.status is api.Status.IN_PROGRESS
    assert task.due_date == date(2026, 12, 10)
    assert task.created_at == task.updated_at == datetime(2026, 12, 1, 1, tzinfo=timezone.utc)
    assert task.completed_at is None
    assert snapshot(database) == before


@pytest.mark.parametrize(
    "changes, expected",
    [({"title": " Updated title "}, ("Updated title", "")),
     ({"description": "New description"}, ("Review literature", "New description")),
     ({"title": "Title", "description": "Body"}, ("Title", "Body")),
     ({"description": ""}, ("Review literature", ""))],
    ids=["TC-T04-title", "TC-T04-description", "TC-T04-both", "TC-T04-clear"],
)
def test_update_preserves_unrelated_data(api, service, database, clock, f2, changes, expected):
    before = snapshot(database)
    clock.instant += timedelta(hours=1)
    updated = service.update_task(f2[0], api.UpdateTask(**changes))
    after = snapshot(database)
    assert after["notes"] == before["notes"]
    assert after["tasks"][1:] == before["tasks"][1:]
    old, row = before["tasks"][0], after["tasks"][0]
    assert row[:2] == old[:2]
    assert row[2:4] == expected
    assert row[4:8] == old[4:8]
    assert row[8:] == (clock.instant.isoformat(), old[9])
    assert updated.created_at == datetime.fromisoformat(old[7])
    assert updated.updated_at == clock.instant
    assert updated == service.get_task(f2[0])


@pytest.mark.parametrize(
    "changes, field",
    [({"title": " "}, "title"), ({"title": None}, "title"),
     ({"description": None}, "description"), ({"description": 42}, "description"),
     ({"title": "Must not persist", "description": 42}, "description")],
)
def test_invalid_update_is_atomic(api, service, database, f2, changes, field):
    before = snapshot(database)
    with pytest.raises(ValueError, match=field):
        service.update_task(f2[0], api.UpdateTask(**changes))
    assert snapshot(database) == before


def test_delete_task_preserves_notes_and_other_tasks(service, database, f2):
    """TC-T05 / FR-11: source note must remain byte-for-byte unchanged."""
    before = snapshot(database)
    deleted = service.delete_task(f2[0])
    after = snapshot(database)
    assert deleted.id == f2[0]
    assert after["notes"] == before["notes"]
    assert after["tasks"] == before["tasks"][1:]


@pytest.mark.parametrize(
    "filters, positions",
    [({}, list(range(7))), ({"status": "TODO"}, [0, 4, 6]),
     ({"priority": "HIGH"}, [0, 5]),
     ({"due_from": date(2026, 12, 9), "due_to": date(2026, 12, 11)}, [0, 1, 6]),
     ({"status": "TODO", "priority": "HIGH"}, [0]),
     ({"due_from": date(2026, 12, 10), "due_to": date(2026, 12, 10)}, [1]),
     ({"due_from": date(2026, 12, 10)}, [1, 6]),
     ({"due_to": date(2026, 12, 8)}, [2, 3, 5]),
     ({"status": "DONE", "priority": "HIGH"}, [])],
    ids=["TC-T07-all", "TC-T07-status", "TC-T07-priority", "TC-T07-range",
         "TC-T07-intersection", "inclusive-equal-bounds", "lower-bound", "upper-bound", "no-match"],
)
def test_list_filters_are_read_only(api, service, database, f2, filters, positions):
    """FR-13: owner-approved inclusive bounds and intersection of all filters."""
    filters = dict(filters)
    if "status" in filters:
        filters["status"] = api.Status(filters["status"])
    if "priority" in filters:
        filters["priority"] = api.Priority(filters["priority"])
    before = snapshot(database)
    assert [task.id for task in service.list_tasks(**filters)] == [f2[i] for i in positions]
    assert snapshot(database) == before


@pytest.mark.parametrize(
    "filters, field",
    [({"status": "UNKNOWN"}, "status"), ({"priority": 42}, "priority"),
     ({"due_from": "2026-02-30"}, "due_from"),
     ({"due_to": datetime(2026, 12, 10)}, "due_to"),
     ({"due_from": date(2026, 12, 11), "due_to": date(2026, 12, 9)}, "range")],
)
def test_invalid_filters_are_explicit_and_read_only(service, database, f2, filters, field):
    before = snapshot(database)
    with pytest.raises(ValueError, match=field):
        service.list_tasks(**filters)
    assert snapshot(database) == before


def test_list_stable_order(service, database, f2):
    """TC-D05-task: creation time then UUID, independent of insertion/title order."""
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE tasks SET created_at = ? WHERE id IN (?, ?)",
                           ("2026-11-01T00:00:00+00:00", str(f2[4]), str(f2[6])))
    before = snapshot(database)
    expected = [f2[4], f2[6], *f2[:4], f2[5]]
    assert [task.id for task in service.list_tasks()] == expected
    assert [task.id for task in service.list_tasks()] == expected
    assert snapshot(database) == before


@pytest.mark.parametrize("query, positions", [("REVIEW", [0, 5, 6]), ("no such task", [])],
                         ids=["TC-T08-case-title-description", "TC-T08-absent"])
def test_task_search_is_read_only(service, database, f2, query, positions):
    before = snapshot(database)
    assert [task.id for task in service.search_tasks(query)] == [f2[i] for i in positions]
    assert snapshot(database) == before


def test_search_is_literal_and_unicode(api, service, database, f2):
    """FR-14, TC-D06-task: literal SQL wildcards and Ukrainian title/description."""
    literal = service.create_task(api.CreateTask(title="Literal 100%", description="A_B"))
    ukrainian = service.create_task(api.CreateTask(title="План статті", description="Огляд літератури"))
    before = snapshot(database)
    for query in ("%", "_"):
        assert [task.id for task in service.search_tasks(query)] == [literal.id]
    for query in ("ПЛАН", "ЛІТЕРАТУРИ"):
        assert [task.id for task in service.search_tasks(query)] == [ukrainian.id]
    assert service.search_tasks("' OR 1=1 --") == []
    assert snapshot(database) == before


@pytest.mark.parametrize("value", [None, 42])
def test_invalid_search_is_explicit(service, database, f2, value):
    before = snapshot(database)
    with pytest.raises(ValueError, match="text"):
        service.search_tasks(value)
    assert snapshot(database) == before


def assert_only_task_fields_changed(before, after, task_id, changed):
    """Independent oracle: only the selected task and field indexes may change."""
    assert after["notes"] == before["notes"]
    assert len(after["tasks"]) == len(before["tasks"])
    for old, new in zip(before["tasks"], after["tasks"], strict=True):
        if old[0] == str(task_id):
            assert all(old[i] == new[i] for i in range(10) if i not in changed)
        else:
            assert old == new


@pytest.mark.parametrize("priority", ["LOW", "MEDIUM", "HIGH"], ids=lambda value: "TC-T09-" + value)
def test_set_priority_preserves_other_fields(api, service, database, clock, f2, priority):
    before = snapshot(database)
    clock.instant += timedelta(hours=1)
    task = service.set_priority(f2[0], api.Priority(priority))
    assert task.priority is api.Priority(priority)
    assert task.updated_at == clock.instant
    after = snapshot(database)
    assert after["tasks"][0][4] == priority
    assert_only_task_fields_changed(before, after, f2[0], {4, 8})
    assert service.get_task(f2[0]) == task


def test_set_replace_and_clear_due_date(api, service, database, clock, f2):
    """TC-T10 / FR-16: calendar dates and null persist with correct timestamps."""
    for due in (date(2026, 12, 15), date(2028, 2, 29), None):
        before = snapshot(database)
        clock.instant += timedelta(hours=1)
        task = service.set_due_date(f2[4], due)
        assert task.due_date == due
        assert task.updated_at == clock.instant
        after = snapshot(database)
        assert after["tasks"][4][6] == (due.isoformat() if due else None)
        assert_only_task_fields_changed(before, after, f2[4], {6, 8})
        assert service.get_task(f2[4]) == task


@pytest.mark.parametrize(
    "field, value", [("priority", "URGENT"), ("priority", None),
                     ("due_date", "2026-02-30"), ("due_date", datetime(2026, 12, 10))],
)
@pytest.mark.parametrize("through_update", [False, True], ids=["setter", "patch"])
def test_invalid_priority_or_date_is_atomic(api, service, database, f2, field, value, through_update):
    before = snapshot(database)
    with pytest.raises(ValueError, match=field):
        if through_update:
            service.update_task(f2[0], api.UpdateTask(title="Must roll back", **{field: value}))
        else:
            getattr(service, "set_" + field)(f2[0], value)
    assert snapshot(database) == before


def test_patch_priority_and_deadline(api, service, database, clock, f2):
    """FR-10: editable priority/date use the same rules as dedicated setters."""
    before = snapshot(database)
    clock.instant += timedelta(hours=1)
    task = service.update_task(f2[2], api.UpdateTask(priority=api.Priority.HIGH, due_date=None))
    assert task.priority is api.Priority.HIGH
    assert task.due_date is None
    assert task.status is api.Status.DONE
    assert task.completed_at == datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
    after = snapshot(database)
    assert after["tasks"][2][4] == "HIGH"
    assert after["tasks"][2][6] is None
    assert_only_task_fields_changed(before, after, f2[2], {4, 6, 8})


def test_status_transition_sequence(api, service, database, clock, f2):
    """TC-T11: entering DONE sets completion time; leaving DONE clears it."""
    for status in (api.Status.IN_PROGRESS, api.Status.DONE, api.Status.TODO, api.Status.CANCELLED):
        before = snapshot(database)
        clock.instant += timedelta(minutes=1)
        task = service.set_status(f2[0], status)
        assert task.status is status
        assert task.updated_at == clock.instant
        assert task.completed_at == (clock.instant if status is api.Status.DONE else None)
        after = snapshot(database)
        assert after["tasks"][0][5] == status.value
        assert after["tasks"][0][9] == (clock.instant.isoformat() if status is api.Status.DONE else None)
        assert_only_task_fields_changed(before, after, f2[0], {5, 8, 9})
        assert service.get_task(f2[0]) == task


@pytest.mark.parametrize("old_status", ["TODO", "IN_PROGRESS", "DONE", "CANCELLED"])
@pytest.mark.parametrize("new_status", ["TODO", "IN_PROGRESS", "DONE", "CANCELLED"])
def test_status_transition_matrix(api, service, database, clock, f2, old_status, new_status):
    """TC-T11 boundaries: all allowed transitions, including repeated DONE."""
    original_completion = "2026-12-02T12:00:00+00:00" if old_status == "DONE" else None
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE tasks SET status = ?, completed_at = ? WHERE id = ?",
                           (old_status, original_completion, str(f2[0])))
    before = snapshot(database)
    changed = service.update_task(f2[0], api.UpdateTask(status=api.Status(new_status)))
    expected = None
    if new_status == "DONE":
        expected = datetime.fromisoformat(original_completion) if old_status == "DONE" else clock.instant
    assert changed.status is api.Status(new_status)
    assert changed.completed_at == expected
    assert changed.updated_at == clock.instant
    after = snapshot(database)
    assert after["tasks"][0][5] == new_status
    assert after["tasks"][0][9] == (expected.isoformat() if expected else None)
    assert_only_task_fields_changed(before, after, f2[0], {5, 8, 9})


@pytest.mark.parametrize("value", ["BLOCKED", None, 42], ids=["TC-T12-unknown", "null", "type"])
@pytest.mark.parametrize("through_update", [False, True], ids=["setter", "patch"])
def test_invalid_status_is_atomic(api, service, database, f2, value, through_update):
    before = snapshot(database)
    with pytest.raises(ValueError, match="status"):
        if through_update:
            service.update_task(f2[0], api.UpdateTask(title="Must roll back", status=value))
        else:
            service.set_status(f2[0], value)
    assert snapshot(database) == before


@pytest.mark.parametrize(
    "reference, positions", [(date(2026, 12, 10), [0, 5]), (date(2026, 12, 11), [0, 1, 5])],
    ids=["TC-T13-reference-10", "TC-T13-reference-11"],
)
def test_overdue_rules_are_read_only(service, database, f2, reference, positions):
    """FR-18 / DR-02: exclude today, future, null dates and closed statuses."""
    before = snapshot(database)
    assert [task.id for task in service.list_overdue(reference)] == [f2[i] for i in positions]
    assert snapshot(database) == before


def test_calendar_timezone_and_explicit_reference(api, service, database, clock, f2):
    """TC-D02: 22:30 UTC is the next calendar day in the fixture's Kyiv timezone."""
    clock.instant = datetime(2026, 12, 9, 22, 30, tzinfo=timezone.utc)
    before = snapshot(database)
    assert [task.id for task in service.list_overdue()] == [f2[0], f2[5]]
    utc_service = api.TasksService(database, clock=clock, calendar_timezone="UTC")
    try:
        assert [task.id for task in utc_service.list_overdue()] == [f2[5]]
        assert [task.id for task in utc_service.list_overdue(date(2026, 12, 10))] == [f2[0], f2[5]]
        clock.instant = datetime(2026, 12, 9)  # Explicit reference must not consult the clock.
        assert [task.id for task in utc_service.list_overdue(date(2026, 12, 10))] == [f2[0], f2[5]]
    finally:
        utc_service.close()
    assert snapshot(database) == before


@pytest.mark.parametrize("value", ["2026-02-30", datetime(2026, 12, 10), 42])
def test_invalid_overdue_reference_is_explicit(service, database, f2, value):
    before = snapshot(database)
    with pytest.raises(ValueError, match="reference_date"):
        service.list_overdue(value)
    assert snapshot(database) == before


@pytest.mark.parametrize("value", ["Invalid/Timezone", "", None, 42])
def test_calendar_timezone_configuration_is_explicit(api, database, f2, value):
    before = snapshot(database)
    with pytest.raises(ValueError, match="calendar_timezone"):
        api.TasksService(database, calendar_timezone=value)
    assert snapshot(database) == before


def test_summary_matches_independent_f2_counts(api, service, database, f2):
    """TC-R04 / FR-21: literal fixture oracle, not the service's counting logic."""
    before = snapshot(database)
    summary = service.task_summary(date(2026, 12, 10))
    assert summary.by_status == {api.Status.TODO: 3, api.Status.IN_PROGRESS: 2,
                                 api.Status.DONE: 1, api.Status.CANCELLED: 1}
    assert summary.by_priority == {api.Priority.LOW: 2, api.Priority.MEDIUM: 3, api.Priority.HIGH: 2}
    assert summary.overdue == 2
    assert snapshot(database) == before


def test_summary_empty_database(api, service, database):
    """TC-R05: include every status and priority with zero counts."""
    before = snapshot(database)
    summary = service.task_summary(date(2026, 12, 10))
    assert summary.by_status == {api.Status.TODO: 0, api.Status.IN_PROGRESS: 0,
                                 api.Status.DONE: 0, api.Status.CANCELLED: 0}
    assert summary.by_priority == {api.Priority.LOW: 0, api.Priority.MEDIUM: 0, api.Priority.HIGH: 0}
    assert summary.overdue == 0
    assert service.list_overdue(date(2026, 12, 10)) == []
    assert snapshot(database) == before


def test_summary_is_recomputed_from_stored_data(api, service, database, f2):
    service.task_summary(date(2026, 12, 10))
    service.update_task(f2[0], api.UpdateTask(status=api.Status.DONE, priority=api.Priority.LOW))
    before = snapshot(database)
    summary = service.task_summary(date(2026, 12, 10))
    assert summary.by_status == {api.Status.TODO: 2, api.Status.IN_PROGRESS: 2,
                                 api.Status.DONE: 2, api.Status.CANCELLED: 1}
    assert summary.by_priority == {api.Priority.LOW: 3, api.Priority.MEDIUM: 3, api.Priority.HIGH: 1}
    assert summary.overdue == 1
    assert snapshot(database) == before


def test_summary_uses_calendar_timezone(api, service, database, clock, f2):
    clock.instant = datetime(2026, 12, 9, 22, 30, tzinfo=timezone.utc)
    before = snapshot(database)
    assert service.task_summary().overdue == 2
    utc_service = api.TasksService(database, calendar_timezone="UTC", clock=clock)
    try:
        assert utc_service.task_summary().overdue == 1
        assert utc_service.task_summary(date(2026, 12, 10)).overdue == 2
    finally:
        utc_service.close()
    assert snapshot(database) == before


def test_invalid_summary_reference_is_explicit(service, database, f2):
    before = snapshot(database)
    with pytest.raises(ValueError, match="reference_date"):
        service.task_summary("2026-02-30")
    assert snapshot(database) == before


def addressed_operation(service, api, operation, task_id):
    arguments = {
        "update_task": (api.UpdateTask(title="Changed"),),
        "set_priority": (api.Priority.LOW,),
        "set_due_date": (date(2026, 12, 15),),
        "set_status": (api.Status.DONE,),
    }
    return getattr(service, operation)(task_id, *arguments.get(operation, ()))


ADDRESSED = ["get_task", "update_task", "delete_task", "set_priority", "set_due_date", "set_status"]


@pytest.mark.parametrize("operation", ADDRESSED, ids=lambda name: "TC-T14-" + name)
def test_unknown_task_is_explicit_not_found(api, service, database, f2, operation):
    before = snapshot(database)
    unknown = UUID(int=999)
    with pytest.raises(LookupError, match="task not found") as error:
        addressed_operation(service, api, operation, unknown)
    assert isinstance(error.value, api.NotFoundError)
    assert error.value.task_id == unknown
    assert snapshot(database) == before


@pytest.mark.parametrize("operation", ADDRESSED)
@pytest.mark.parametrize("value", [None, 42, "not-a-uuid", str(UUID(int=101))])
def test_addressed_operations_require_uuid(api, service, database, f2, operation, value):
    before = snapshot(database)
    with pytest.raises(api.ValidationError, match="task_id"):
        addressed_operation(service, api, operation, value)
    assert snapshot(database) == before


@pytest.mark.parametrize("operation", ["create_task", "update_task"])
@pytest.mark.parametrize("value", [None, {"title": "Unparsed"}, "Raw command"])
def test_commands_require_typed_inputs(api, service, database, f2, operation, value):
    before = snapshot(database)
    with pytest.raises(api.ValidationError, match="command"):
        if operation == "create_task":
            service.create_task(value)
        else:
            service.update_task(f2[0], value)
    assert snapshot(database) == before


def test_task_results_are_detached_and_immutable(api, service, database):
    task = service.create_task(api.CreateTask(title="Immutable"))
    before = snapshot(database)
    with pytest.raises(FrozenInstanceError):
        task.title = "Bypass"
    assert service.get_task(task.id) == task
    assert snapshot(database) == before


@pytest.mark.parametrize("operation, event", [("create_task", "INSERT"), ("update_task", "UPDATE"),
    ("delete_task", "DELETE"), ("set_priority", "UPDATE"), ("set_due_date", "UPDATE"),
    ("set_status", "UPDATE")])
def test_storage_failures_roll_back_all_domain_effects(api, service, database, f2, operation, event):
    """TC-D03: fault after a write and unrelated note/task effects must all roll back."""
    condition = "1" if event == "INSERT" else f"{'OLD' if event == 'DELETE' else 'NEW'}.id = '{f2[0]}'"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            f"CREATE TRIGGER injected_failure AFTER {event} ON tasks WHEN {condition} BEGIN "
            "UPDATE notes SET content = 'Synthetic failure' WHERE id = '00000000-0000-0000-0000-000000000001'; "
            f"UPDATE tasks SET description = 'Synthetic failure' WHERE id = '{f2[1]}'; "
            "SELECT RAISE(FAIL, 'injected storage failure'); END;"
        )
    before = snapshot(database)
    with pytest.raises(sqlite3.IntegrityError, match="injected storage failure"):
        if operation == "create_task":
            service.create_task(api.CreateTask(title="Failed task"))
        else:
            addressed_operation(service, api, operation, f2[0])
    assert snapshot(database) == before
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER injected_failure")
    task = service.create_task(api.CreateTask(title="Recovery"))
    assert service.get_task(task.id) == task


@pytest.mark.parametrize("due", [date(2026, 12, 20), None], ids=["date", "cleared-date"])
def test_linked_note_and_task_changes_survive_reopen(api, service, database, clock, due):
    """TC-D04, TC-D06: both entities and the source relationship persist after reopening."""
    note_api = importlib.import_module("notesandtasks.notes")
    notes = note_api.NotesService(database, clock=clock)
    note = notes.create_note(note_api.CreateNote(title="Original note"))
    task = service.create_task(api.CreateTask(title="Original task", note_id=note.id,
                                             due_date=date(2026, 12, 15)))
    clock.instant += timedelta(hours=1)
    final_note = notes.update_note(note.id, note_api.UpdateNote(title="Updated note"))
    final_task = service.update_task(task.id, api.UpdateTask(
        title="План статті", description="Огляд літератури", priority=api.Priority.HIGH,
        due_date=due, status=api.Status.DONE,
    ))
    before = snapshot(database)
    notes.close()
    service.close()
    reopened = api.TasksService(database, calendar_timezone="Europe/Kyiv", clock=clock)
    reopened_notes = note_api.NotesService(database, clock=clock)
    try:
        assert reopened.get_task(task.id) == final_task
        assert reopened_notes.get_note(note.id) == final_note
        assert final_task.note_id == note.id
        assert final_task.completed_at == clock.instant
        assert [task.id for task in reopened.search_tasks("ЛІТЕРАТУРИ")] == [final_task.id]
        assert [task.id for task in reopened.search_tasks("ПЛАН")] == [final_task.id]
        assert snapshot(database) == before
    finally:
        reopened.close()
        reopened_notes.close()


def test_task_links_preserve_existing_note_deletion_rule(service, database, clock, f1, f2):
    """TC-N04 / DR-08 regression now that task creation introduces real note links."""
    before = snapshot(database)
    note_api = importlib.import_module("notesandtasks.notes")
    notes = note_api.NotesService(database, clock=clock)
    try:
        notes.delete_note(f1[0])
    finally:
        notes.close()
    after = snapshot(database)
    assert after["notes"] == before["notes"][1:]
    assert after["tasks"] == [
        (row[0], None, *row[2:8], clock.instant.isoformat(), row[9]) if i < 3 else row
        for i, row in enumerate(before["tasks"])
    ]
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_archive_restore_preserve_linked_tasks(service, database, clock, f1, f2):
    """TC-N10 full F2 regression: archive/restore must not touch linked tasks."""
    before = snapshot(database)
    note_api = importlib.import_module("notesandtasks.notes")
    notes = note_api.NotesService(database, clock=clock)
    try:
        for operation in (notes.archive_note, notes.restore_note):
            clock.instant += timedelta(hours=1)
            operation(f1[0])
            after = snapshot(database)
            assert after["tasks"] == before["tasks"]
            assert after["notes"][1:] == before["notes"][1:]
            assert after["notes"][0][:5] == before["notes"][0][:5]
    finally:
        notes.close()
