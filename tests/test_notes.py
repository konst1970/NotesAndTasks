"""Deterministic Stage 2 note contracts with independent SQLite state checks."""

from dataclasses import dataclass, FrozenInstanceError
from datetime import datetime, timedelta, timezone
import importlib
import json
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
    return importlib.import_module("notesandtasks.notes")


@pytest.fixture
def clock():
    return FixedClock()


@pytest.fixture
def database(tmp_path):
    return tmp_path / "notes.sqlite3"


@pytest.fixture
def service(api, database, clock):
    instance = api.NotesService(database, clock=clock)
    yield instance
    instance.close()


def snapshot(database):
    """Read persisted fields without application queries or domain logic."""
    with sqlite3.connect(database) as connection:
        return connection.execute(
            "SELECT id, title, content, tags, created_at, updated_at, archived "
            "FROM notes ORDER BY id"
        ).fetchall()


@pytest.fixture
def f1(service, database):
    """Seed TEST_SPEC F1 directly; no application operation defines the oracle."""
    records = [
        ("Research plan", "Review literature and prepare results.", ("research", "work"), 0),
        ("Meeting notes", "Review budget; call supplier.", ("work",), 0),
        ("Архів", "Старий план дослідження", ("research",), 1),
        ("План статті", "Підготувати огляд літератури", ("research",), 0),
        ("Literal 100%", "A_B and 100%", ("literal",), 0),
    ]
    ids = [UUID(int=index) for index in range(1, 6)]
    with sqlite3.connect(database) as connection:
        for index, (title, content, tags, archived) in enumerate(records):
            stamp = datetime(2026, 12, 1, index, tzinfo=timezone.utc).isoformat()
            connection.execute(
                "INSERT INTO notes VALUES (?, ?, ?, ?, ?, ?, ?)",
                (str(ids[index]), title, content, json.dumps(tags), stamp, stamp, archived),
            )
    return ids


@pytest.mark.parametrize(
    "fields",
    [{"title": "Project idea"},
     {"title": "Research plan", "content": "Review literature.",
      "tags": ("research", "work")}],
    ids=["TC-N01-title-only", "TC-N01-full"],
)
def test_create_note(api, service, database, clock, fields):
    """FR-01, note portion of TC-D08: UUIDs, fields, UTC and defaults."""
    first = service.create_note(api.CreateNote(**fields))
    second = service.create_note(api.CreateNote(title="Another synthetic note"))

    assert isinstance(first.id, UUID)
    assert isinstance(second.id, UUID)
    assert first.id != second.id
    assert first.title == fields["title"]
    assert first.content == fields.get("content", "")
    assert first.tags == fields.get("tags", ())
    assert first.archived is False
    assert first.created_at == first.updated_at == clock.instant
    assert first.created_at.utcoffset() == timedelta(0)
    rows = {row[0]: row for row in snapshot(database)}
    assert len(rows) == 2
    row = rows[str(first.id)]
    assert row[1:3] == (first.title, first.content)
    assert json.loads(row[3]) == list(first.tags)
    assert datetime.fromisoformat(row[4]) == clock.instant
    assert row[4] == row[5]
    assert row[6] == 0


@pytest.mark.parametrize(
    "fields, field",
    [({}, "title"), ({"title": None}, "title"),
     ({"title": ""}, "title"), ({"title": " \t\n"}, "title"),
     ({"title": 42}, "title"),
     ({"title": "Valid", "content": None}, "content"),
     ({"title": "Valid", "content": 42}, "content"),
     ({"title": "Valid", "tags": ("work", " ")}, "tags"),
     ({"title": "Valid", "tags": ("",)}, "tags"),
     ({"title": "Valid", "tags": "work"}, "tags"),
     ({"title": "Valid", "tags": (42,)}, "tags")],
    ids=["TC-N02-missing", "TC-N02-null", "TC-N02-empty", "TC-N02-blank",
         "TC-N02-wrong-type", "content-null", "content-wrong-type",
         "TC-D01-blank-tag", "TC-D01-empty-tag", "tags-string", "tag-wrong-type"],
)
def test_invalid_creation_is_atomic(api, service, database, fields, field):
    """FR-01, DR-01/04, NFR-03: validation leaves all notes unchanged."""
    service.create_note(api.CreateNote(title="Unrelated synthetic record"))
    before = snapshot(database)
    with pytest.raises(ValueError, match=field):
        service.create_note(api.CreateNote(**fields))
    assert snapshot(database) == before


def test_normalizes_titles_and_unique_tags(api, service, database):
    """TC-D01 note portion: trim, casefold and deduplicate Unicode tags."""
    note = service.create_note(api.CreateNote(
        title=" \tПлан статті \n", content=" Keep text spacing. ",
        tags=(" Work ", "WORK", " Дослідження ", "дослідження"),
    ))
    assert note.title == "План статті"
    assert note.content == " Keep text spacing. "
    assert set(note.tags) == {"work", "дослідження"}
    assert len(note.tags) == 2
    row = snapshot(database)[0]
    assert row[1:3] == (note.title, note.content)
    assert set(json.loads(row[3])) == {"work", "дослідження"}


def test_clock_is_converted_to_utc(api, service, database, clock):
    """TC-D08-note: UTC storage even with an offset-aware injected clock."""
    clock.instant = datetime(2026, 12, 10, 14, tzinfo=timezone(timedelta(hours=2)))
    note = service.create_note(api.CreateNote(title="Offset clock"))
    assert note.created_at == datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
    assert note.created_at.utcoffset() == timedelta(0)
    assert datetime.fromisoformat(snapshot(database)[0][4]).utcoffset() == timedelta(0)


def test_naive_clock_is_rejected_without_mutation(api, service, database, clock):
    """SRS 4.1 UTC invariant: never guess the timezone of a naive clock."""
    before = snapshot(database)
    clock.instant = datetime(2026, 12, 10, 12)
    with pytest.raises(ValueError, match="clock"):
        service.create_note(api.CreateNote(title="Naive clock"))
    assert snapshot(database) == before


def test_retrieve_note_is_read_only(api, service, database, f1):
    """TC-N05 / FR-04: retrieve complete N2 without any state mutation."""
    before = snapshot(database)
    note = service.get_note(f1[1])
    assert note.id == f1[1]
    assert note.title == "Meeting notes"
    assert note.content == "Review budget; call supplier."
    assert note.tags == ("work",)
    assert note.archived is False
    assert note.created_at == note.updated_at == datetime(2026, 12, 1, 1, tzinfo=timezone.utc)
    assert snapshot(database) == before


@pytest.mark.parametrize(
    "changes, expected",
    [({"title": " Updated title "}, ("Updated title", "Review literature and prepare results.", ["research", "work"])),
     ({"content": "New text"}, ("Research plan", "New text", ["research", "work"])),
     ({"content": ""}, ("Research plan", "", ["research", "work"])),
     ({"tags": (" NEW ", "new")}, ("Research plan", "Review literature and prepare results.", ["new"])),
     ({"tags": ()}, ("Research plan", "Review literature and prepare results.", []))],
    ids=["TC-N03-title", "TC-N03-content", "TC-N03-clear-content", "TC-N03-tags", "TC-N03-clear-tags"],
)
def test_update_preserves_identity_and_unrelated_fields(api, service, database, clock, f1, changes, expected):
    """FR-02 / TC-D08-note: patch individual fields with an advanced UTC clock."""
    before = snapshot(database)
    clock.instant += timedelta(hours=1)
    note = service.update_note(f1[0], api.UpdateNote(**changes))
    rows = snapshot(database)
    assert rows[1:] == before[1:]
    row = rows[0]
    assert row[0] == str(f1[0])
    assert (row[1], row[2], json.loads(row[3])) == expected
    assert row[4] == before[0][4]
    assert row[5] == clock.instant.isoformat()
    assert row[6] == before[0][6]
    assert note.id == f1[0]
    assert note.created_at == datetime.fromisoformat(before[0][4])
    assert note.updated_at == clock.instant
    assert service.get_note(note.id) == note


@pytest.mark.parametrize(
    "changes, field",
    [({"title": " "}, "title"), ({"title": None}, "title"),
     ({"title": 42}, "title"), ({"content": 42}, "content"),
     ({"content": None}, "content"), ({"tags": None}, "tags"),
     ({"tags": "work"}, "tags"), ({"tags": ("valid", " ")}, "tags"),
     ({"title": "Should roll back", "tags": (" ",)}, "tags")],
    ids=["blank-title", "null-title", "title-type", "content-type", "null-content",
         "null-tags", "tags-type", "blank-tag", "TC-D03-invalid-multifield"],
)
def test_invalid_update_is_atomic(api, service, database, f1, changes, field):
    """TC-N03-negative / DR-04: invalid updates never partially apply."""
    before = snapshot(database)
    with pytest.raises(ValueError, match=field):
        service.update_note(f1[0], api.UpdateNote(**changes))
    assert snapshot(database) == before


@pytest.mark.parametrize("include_archived", [False, True], ids=["TC-N06-default", "TC-N06-inclusive"])
def test_list_notes_is_ordered_and_read_only(service, database, f1, include_archived):
    """FR-05: F1 default/inclusive lists contain precisely the expected notes."""
    before = snapshot(database)
    result = service.list_notes(include_archived=include_archived)
    assert [note.id for note in result] == (f1 if include_archived else [f1[i] for i in (0, 1, 3, 4)])
    for note in result:
        assert note == service.get_note(note.id)
    assert snapshot(database) == before


def test_list_empty_database(service):
    """FR-05: no notes is a valid empty result."""
    assert service.list_notes() == []
    assert service.list_notes(include_archived=True) == []


def test_list_order_uses_creation_time_then_identifier(service, database, f1):
    """TC-D05-note: insertion order, title and updated_at cannot control ordering."""
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE notes SET created_at = ? WHERE id IN (?, ?)",
            ("2026-11-01T00:00:00+00:00", str(f1[4]), str(f1[3])),
        )
    before = snapshot(database)
    for _ in range(2):
        assert [note.id for note in service.list_notes(include_archived=True)] == [f1[3], f1[4], *f1[:3]]
    assert snapshot(database) == before


def test_archive_and_restore_preserve_note_data(service, database, clock, f1):
    """TC-N10-note: toggle archive visibility; task preservation waits for Stage 4."""
    before = snapshot(database)
    for operation, archived in ((service.archive_note, True), (service.restore_note, False)):
        clock.instant += timedelta(hours=1)
        note = operation(f1[0])
        rows = snapshot(database)
        assert rows[1:] == before[1:]
        assert rows[0][:5] == before[0][:5]
        assert rows[0][5:] == (clock.instant.isoformat(), int(archived))
        assert note.id == f1[0]
        assert note.archived is archived
        assert note.updated_at == clock.instant
        assert note == service.get_note(note.id)
        assert (note.id in [item.id for item in service.list_notes()]) is (not archived)
        assert note.id in [item.id for item in service.list_notes(include_archived=True)]


@pytest.mark.parametrize(
    "text, options, positions",
    [("REVIEW", {}, [0, 1]),
     ("review", {"tag": " RESEARCH "}, [0]),
     ("архів", {}, []),
     ("АРХІВ", {"include_archived": True}, [2]),
     ("ОГЛЯД", {}, [3]),
     ("%", {}, [4]), ("_", {}, [4]),
     ("no such synthetic text", {}, []),
     ("' OR 1=1 --", {}, []),
     ("", {"tag": "research", "include_archived": True}, [0, 2, 3]),
     ("review", {"tag": "literal", "include_archived": True}, [])],
    ids=["TC-N07-case", "TC-N07-tag", "archive-default", "TC-N07-archive",
         "TC-D06-Ukrainian-content", "TC-N08-percent", "TC-N08-underscore",
         "TC-N08-absent", "literal-SQL-text", "combined-filters", "filter-intersection"],
)
def test_search_is_literal_filtered_and_read_only(service, database, f1, text, options, positions):
    """FR-06: title/content text and optional filters; no SQLite wildcard rules."""
    before = snapshot(database)
    assert [note.id for note in service.search_notes(text, **options)] == [f1[i] for i in positions]
    assert snapshot(database) == before


def test_unicode_survives_reopen_and_search(api, service, database):
    """TC-D06-note: Unicode persistence and title/content search after reopening."""
    ukrainian = service.create_note(api.CreateNote(title="План статті", content="Огляд літератури"))
    english = service.create_note(api.CreateNote(title="Research plan", content="Review literature"))
    service.close()
    reopened = api.NotesService(database)
    try:
        assert reopened.get_note(ukrainian.id) == ukrainian
        assert reopened.get_note(english.id) == english
        assert [note.id for note in reopened.search_notes("ПЛАН")] == [ukrainian.id]
        assert [note.id for note in reopened.search_notes("ЛІТЕРАТУРИ")] == [ukrainian.id]
        assert [note.id for note in reopened.search_notes("REVIEW")] == [english.id]
    finally:
        reopened.close()


@pytest.mark.parametrize(
    "text, options, field",
    [(None, {}, "text"), (42, {}, "text"),
     ("review", {"tag": " "}, "tags"),
     ("review", {"tag": 42}, "tags"),
     ("review", {"include_archived": "false"}, "include_archived")],
    ids=["null-query", "query-type", "blank-tag-filter", "tag-filter-type", "archive-filter-type"],
)
def test_invalid_search_is_explicit_and_read_only(service, database, f1, text, options, field):
    before = snapshot(database)
    with pytest.raises(ValueError, match=field):
        service.search_notes(text, **options)
    assert snapshot(database) == before


def test_invalid_list_filter_is_explicit(service, database, f1):
    before = snapshot(database)
    with pytest.raises(ValueError, match="include_archived"):
        service.list_notes(include_archived="false")
    assert snapshot(database) == before


def test_add_duplicate_and_remove_tag(service, database, clock, f1):
    """TC-N09: owner-approved case-insensitive removal and unique trimmed tags."""
    before = snapshot(database)
    clock.instant += timedelta(hours=1)
    added = service.add_tag(f1[0], " new ")
    assert set(added.tags) == {"research", "work", "new"}
    assert added.updated_at == clock.instant
    duplicated = service.add_tag(f1[0], " NEW ")
    assert set(duplicated.tags) == {"research", "work", "new"}
    assert len(duplicated.tags) == 3
    clock.instant += timedelta(hours=1)
    removed = service.remove_tag(f1[0], " NeW ")
    assert set(removed.tags) == {"research", "work"}
    assert removed.updated_at == clock.instant
    assert service.get_note(f1[0]) == removed
    after = snapshot(database)
    assert after[1:] == before[1:]
    assert after[0][:3] == before[0][:3]
    assert after[0][4] == before[0][4]
    assert after[0][6] == before[0][6]
    assert json.loads(after[0][3]) == ["research", "work"]


@pytest.mark.parametrize("operation", ["add_tag", "remove_tag"])
@pytest.mark.parametrize("value", ["", " \t", None, 42], ids=["empty", "blank", "null", "type"])
def test_invalid_tag_operation_is_atomic(service, database, f1, operation, value):
    """TC-N09-negative: both tag operations validate and leave state unchanged."""
    before = snapshot(database)
    with pytest.raises(ValueError, match="tags"):
        getattr(service, operation)(f1[0], value)
    assert snapshot(database) == before


def test_tag_operations_preserve_archived_state(service, database, clock, f1):
    """FR-07: tags remain editable on archived notes without restoring them."""
    before = snapshot(database)
    clock.instant += timedelta(hours=1)
    added = service.add_tag(f1[2], " Дослідження ")
    assert added.archived is True
    assert set(added.tags) == {"research", "дослідження"}
    clock.instant += timedelta(hours=1)
    removed = service.remove_tag(f1[2], "ДОСЛІДЖЕННЯ")
    assert removed.archived is True
    assert removed.tags == ("research",)
    after = snapshot(database)
    assert after[:2] == before[:2]
    assert after[3:] == before[3:]
    assert after[2][:5] == before[2][:5]


def addressed_operation(service, api, operation, note_id):
    if operation == "update_note":
        return service.update_note(note_id, api.UpdateNote(title="Changed"))
    if operation in ("add_tag", "remove_tag"):
        return getattr(service, operation)(note_id, "work")
    return getattr(service, operation)(note_id)


@pytest.mark.parametrize(
    "operation",
    ["get_note", "update_note", "delete_note", "add_tag", "remove_tag", "archive_note", "restore_note"],
    ids=lambda operation: "TC-N11-" + operation,
)
def test_unknown_note_is_explicit_not_found(api, service, database, f1, operation):
    """Approved missing-ID convention: never confuse unknown IDs with empty data."""
    unknown = UUID(int=999)
    before = snapshot(database)
    with pytest.raises(LookupError, match="not found") as error:
        addressed_operation(service, api, operation, unknown)
    assert isinstance(error.value, api.NotFoundError)
    assert error.value.note_id == unknown
    assert snapshot(database) == before


@pytest.mark.parametrize("index", [0, 2], ids=["TC-N04-active-note-only", "TC-N04-archived-note-only"])
def test_delete_removes_only_target_note(api, service, database, f1, index):
    """FR-03 note-only portion; linked-task preservation remains deferred."""
    before = snapshot(database)
    deleted = service.delete_note(f1[index])
    assert deleted.id == f1[index]
    assert snapshot(database) == [row for row in before if row[0] != str(f1[index])]
    with pytest.raises(LookupError, match="not found"):
        service.get_note(f1[index])


@pytest.mark.parametrize(
    "operation",
    ["get_note", "update_note", "delete_note", "add_tag", "remove_tag", "archive_note", "restore_note"],
)
@pytest.mark.parametrize("value", [None, 42, "not-a-uuid", str(UUID(int=1))])
def test_addressed_operations_require_uuid_inputs(api, service, database, f1, operation, value):
    """EI-01 / NFR-03: internal typed boundary takes UUID objects, not raw strings."""
    before = snapshot(database)
    with pytest.raises(ValueError, match="note_id"):
        addressed_operation(service, api, operation, value)
    assert snapshot(database) == before


@pytest.mark.parametrize("value", [None, {"title": "Unparsed payload"}, "Unparsed command"])
@pytest.mark.parametrize("operation", ["create_note", "update_note"])
def test_commands_require_their_typed_input(api, service, database, f1, operation, value):
    """EI-01: malformed adapter input must produce an explicit boundary error."""
    before = snapshot(database)
    with pytest.raises(ValueError, match="command"):
        if operation == "create_note":
            service.create_note(value)
        else:
            service.update_note(f1[0], value)
    assert snapshot(database) == before


def test_result_and_input_tags_cannot_mutate_persisted_data(api, service, database):
    """EI-01 / TC-D08-note: detached immutable results preserve domain invariants."""
    tags = ["work"]
    note = service.create_note(api.CreateNote(title="Immutable record", tags=tags))
    before = snapshot(database)
    tags.append("extra")
    with pytest.raises(FrozenInstanceError):
        note.title = "Bypassed service"
    assert note.tags == ("work",)
    assert service.get_note(note.id) == note
    assert snapshot(database) == before


@pytest.mark.parametrize(
    "operation, event, condition",
    [("create_note", "INSERT", "1"),
     ("update_note", "UPDATE", "NEW.id"),
     ("delete_note", "DELETE", "OLD.id"),
     ("add_tag", "UPDATE", "NEW.id"),
     ("remove_tag", "UPDATE", "NEW.id"),
     ("archive_note", "UPDATE", "NEW.id"),
     ("restore_note", "UPDATE", "NEW.id")],
    ids=lambda value: str(value),
)
def test_storage_failure_rolls_back_all_note_effects(api, service, database, f1, operation, event, condition):
    """TC-D03-note: fail after writing unrelated data; verify transaction rollback."""
    predicate = "1" if condition == "1" else f"{condition} = '{f1[0]}'"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            f"CREATE TRIGGER injected_failure AFTER {event} ON notes WHEN {predicate} "
            "BEGIN UPDATE notes SET content = 'Synthetic fault effect' "
            f"WHERE id = '{f1[1]}'; "
            "SELECT RAISE(FAIL, 'injected storage failure'); END;"
        )
    before = snapshot(database)
    with pytest.raises(sqlite3.IntegrityError, match="injected storage failure"):
        if operation == "create_note":
            service.create_note(api.CreateNote(title="Failed synthetic insertion"))
        else:
            addressed_operation(service, api, operation, f1[0])
    assert snapshot(database) == before
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER injected_failure")
    recovered = service.create_note(api.CreateNote(title="Recovery after rollback"))
    assert service.get_note(recovered.id) == recovered
    assert len(snapshot(database)) == len(before) + 1


def test_note_changes_survive_reopening(api, service, database, clock, f1):
    """TC-D04-note subset: creation, edits, tags, archiving and deletion persist."""
    created = service.create_note(api.CreateNote(title="Restart test", tags=("initial",)))
    clock.instant += timedelta(hours=1)
    service.update_note(created.id, api.UpdateNote(title="Updated", content="Persisted text"))
    service.add_tag(created.id, "FINAL")
    service.remove_tag(created.id, "INITIAL")
    final = service.archive_note(created.id)
    service.delete_note(f1[0])
    before = snapshot(database)
    service.close()
    reopened = api.NotesService(database, clock=clock)
    try:
        assert reopened.get_note(created.id) == final
        assert final.title == "Updated"
        assert final.content == "Persisted text"
        assert final.tags == ("final",)
        assert final.created_at == clock.instant - timedelta(hours=1)
        assert final.updated_at == clock.instant
        assert final.archived is True
        with pytest.raises(LookupError, match="not found"):
            reopened.get_note(f1[0])
        assert {note.id for note in reopened.list_notes(include_archived=True)} == {*f1[1:], created.id}
        assert created.id not in {note.id for note in reopened.list_notes()}
        assert snapshot(database) == before
    finally:
        reopened.close()
