"""Shared services participate in an outer atomic event transaction."""

import sqlite3

import pytest

from tests.test_events import note_api, notes
from tests.test_tasks import api, clock, database, snapshot
from tests.test_audit import audit_rows


@pytest.mark.parametrize("commit", [False, True])
def test_borrowed_connection_preserves_outer_transaction(note_api, notes, api, database, clock, commit):
    """DR-04 / TC-A07 foundation: neither public operation commits the outer unit."""
    shared = notes._connection
    tasks = api.TasksService(database, calendar_timezone="Europe/Kyiv", clock=clock,
                             audit_clock=clock, connection=shared)
    try:
        shared.execute("BEGIN IMMEDIATE")
        note = notes.create_note(note_api.CreateNote(title="Atomic source"))
        task = tasks.create_task(api.CreateTask(title="Atomic task", note_id=note.id))
        assert shared.in_transaction
        with sqlite3.connect(database) as observer:
            assert observer.execute("SELECT count(*) FROM notes").fetchone() == (0,)
            assert observer.execute("SELECT count(*) FROM tasks").fetchone() == (0,)
            assert observer.execute("SELECT count(*) FROM audit_records").fetchone() == (0,)
        shared.commit() if commit else shared.rollback()
        state = snapshot(database)
        assert len(state["notes"]) == len(state["tasks"]) == int(commit)
        assert len(audit_rows(database)) == 2 * int(commit)
    finally:
        tasks.close()
    # Borrowers must never close the owner's connection.
    assert notes.list_notes() == ([note] if commit else [])


def test_failed_operation_rolls_back_only_its_savepoint(note_api, notes, database):
    shared = notes._connection
    shared.execute("BEGIN IMMEDIATE")
    first = notes.create_note(note_api.CreateNote(title="Preserve outer work"))
    with pytest.raises(ValueError):
        notes.create_note(note_api.CreateNote(title=" "))
    assert shared.in_transaction
    second = notes.create_note(note_api.CreateNote(title="Continue outer work"))
    shared.commit()
    assert {row.id for row in notes.list_notes()} == {first.id, second.id}
    assert [row["outcome"] for row in audit_rows(database)[:3]] == ["SUCCESS","FAILURE","SUCCESS"]


def test_failure_audit_unavailable_cannot_commit_outer_domain_work(note_api, notes, database):
    shared = notes._connection
    shared.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON audit_records BEGIN SELECT RAISE(ABORT, 'synthetic'); END")
    shared.execute("BEGIN IMMEDIATE")
    from notesandtasks.audit import AuditError
    with pytest.raises(AuditError):
        notes.create_note(note_api.CreateNote(title="Must not commit"))
    assert shared.in_transaction
    shared.rollback()
    assert snapshot(database) == {"notes":[],"tasks":[]}
