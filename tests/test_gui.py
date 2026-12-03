"""Real Tk widget acceptance; synthetic SQLite fixtures and independent state."""

import importlib
import json
import sqlite3
from uuid import UUID

import pytest

from tests.test_tasks import api, clock, database, service, f1, f2, snapshot


@pytest.fixture(scope="session")
def gui_root():
    tk = pytest.importorskip("tkinter", reason="GUI requires Tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(f"GUI requires a display: {error}")
    yield root
    root.destroy()


@pytest.fixture
def ui(database, service, clock, gui_root):
    root = gui_root
    notes = None
    app = None
    errors = []
    root.report_callback_exception = lambda *error: errors.append(error)
    try:
        module = importlib.import_module("notesandtasks.gui")
        notes = importlib.import_module("notesandtasks.notes").NotesService(database, clock=clock)
        app = module.App(root, notes, service)
        root.update()
        yield app
        assert not errors, errors
    finally:
        if app is not None:
            app.destroy()
        root.update_idletasks()
        assert not root.winfo_children()
        if notes is not None:
            notes.close()


def visible(ui, name):
    page = ui.note_page if name.startswith("note.") else ui.task_page
    if ui.tabs.select() != str(page):
        ui.tabs.select(page)
        ui.update()
    ui.update_idletasks()
    assert ui.widgets[name].winfo_viewable(), name


def put(ui, name, value):
    visible(ui, name)
    widget = ui.widgets[name]
    if widget.winfo_class() == "TCombobox":
        widget.set(str(value))
    elif widget.winfo_class() == "Text":
        widget.delete("1.0", "end")
        widget.insert("1.0", str(value))
    else:
        widget.delete(0, "end")
        widget.insert(0, str(value))


def click(ui, name):
    visible(ui, name)
    ui.widgets[name].invoke()
    ui.update()


def select(ui, entity, identifier):
    visible(ui, entity + ".list")
    tree = ui.widgets[entity + ".list"]
    tree.selection_set(str(identifier))
    tree.event_generate("<<TreeviewSelect>>")
    ui.update()


def rows(ui, entity):
    return ui.widgets[entity + ".list"].get_children()


def test_note_creation_unicode_tags_and_validation(ui, database):
    click(ui, "note.create")
    assert "title" in ui.message.get() and snapshot(database)["notes"] == []
    put(ui, "note.title", " План статті ")
    put(ui, "note.content", "Огляд літератури")
    put(ui, "note.tag", " WORK ")
    click(ui, "note.tag-add")
    click(ui, "note.create")
    state = snapshot(database)
    note = state["notes"][0]
    assert UUID(note[0]) and note[1:4] == ("План статті", "Огляд літератури", '["work"]')
    assert rows(ui, "note") == (note[0],)
    assert ui.widgets["note.title"].get() == note[1]


@pytest.mark.parametrize("case", ["get", "update", "list", "search", "tag-add", "tag-remove", "archive", "restore", "delete"])
def test_note_controls_match_expected_state(ui, database, f1, f2, case):
    click(ui, "note.refresh")
    before = snapshot(database)
    select(ui, "note", f1[0])
    assert ui.widgets["note.content"].get("1.0", "end-1c") == "Review literature and prepare results."
    if case == "get":
        assert ui.widgets["note.title"].get() == "Research plan"
    elif case == "update":
        put(ui, "note.title", "Changed")
        put(ui, "note.content", "")
        click(ui, "note.save")
        assert snapshot(database)["notes"][0][1:3] == ("Changed", "")
    elif case in ("tag-add", "tag-remove"):
        put(ui, "note.tag", " NEW " if case == "tag-add" else "WORK")
        click(ui, "note." + case)
        assert json.loads(snapshot(database)["notes"][0][3]) == (["new", "research", "work"] if case == "tag-add" else ["research"])
    elif case == "list":
        assert rows(ui, "note") == tuple(str(f1[i]) for i in (0, 1, 3, 4))
    elif case == "search":
        put(ui, "note.query", "REVIEW")
        put(ui, "note.filter-tag", "research")
        click(ui, "note.search")
        assert rows(ui, "note") == (str(f1[0]),)
    elif case == "archive":
        click(ui, "note.archive")
        assert str(f1[0]) not in rows(ui, "note")
        assert snapshot(database)["notes"][0][6] == 1
    elif case == "restore":
        click(ui, "note.include-archived")
        click(ui, "note.refresh")
        select(ui, "note", f1[2])
        click(ui, "note.restore")
        assert snapshot(database)["notes"][2][6] == 0
    else:
        ui.confirm = lambda *args: False
        click(ui, "note.delete")
        assert snapshot(database) == before
        ui.confirm = lambda *args: True
        click(ui, "note.delete")
        after = snapshot(database)
        assert after["notes"] == before["notes"][1:]
        assert all(row[1] is None for row in after["tasks"][:3])
        assert len(after["tasks"]) == 7
    if case in ("get", "list", "search"):
        assert snapshot(database) == before


def test_note_invalid_edit_and_stale_selection_are_visible_and_atomic(ui, database, f1):
    click(ui, "note.refresh")
    select(ui, "note", f1[0])
    before = snapshot(database)
    put(ui, "note.title", " ")
    click(ui, "note.save")
    assert "title" in ui.message.get() and snapshot(database) == before
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM notes WHERE id = ?", (str(f1[0]),))
    click(ui, "note.save")
    assert "not found" in ui.message.get()


def task_open(ui, identifier):
    ui.tabs.select(ui.task_page)
    click(ui, "task.refresh")
    select(ui, "task", identifier)


def test_task_create_defaults_and_full_form(ui, database, f1):
    put(ui, "task.title", " First ")
    click(ui, "task.create")
    first = snapshot(database)["tasks"][0]
    assert first[2:7] == ("First", "", "MEDIUM", "TODO", None)
    assert first[1] is first[9] is None
    click(ui, "task.new")
    put(ui, "task.title", "План")
    put(ui, "task.description", "Огляд")
    put(ui, "task.priority", "HIGH")
    put(ui, "task.due-date", "2026-12-15")
    put(ui, "task.note-id", f1[0])
    click(ui, "task.create")
    row = next(row for row in snapshot(database)["tasks"] if row[0] != first[0])
    assert row[1:7] == (str(f1[0]), "План", "Огляд", "HIGH", "TODO", "2026-12-15")


@pytest.mark.parametrize("case", ["get", "update", "delete", "list", "filter", "search", "priority", "due-date",
                                 "clear-due", "status", "overdue", "link", "unlink", "for-note", "summary"])
def test_task_controls(ui, database, f1, f2, case):
    task_open(ui, f2[0])
    before = snapshot(database)
    if case == "get":
        assert ui.widgets["task.title"].get() == "Review literature"
        assert ui.widgets["task.priority"].get() == "HIGH"
    elif case == "update":
        put(ui, "task.title", "Changed")
        put(ui, "task.description", "Текст")
        click(ui, "task.save")
        assert snapshot(database)["tasks"][0][2:4] == ("Changed", "Текст")
    elif case == "delete":
        ui.confirm = lambda *args: False
        click(ui, "task.delete")
        assert snapshot(database) == before
        ui.confirm = lambda *args: True
        click(ui, "task.delete")
        assert snapshot(database)["tasks"] == before["tasks"][1:]
        assert snapshot(database)["notes"] == before["notes"]
    elif case in ("list", "filter", "search", "overdue", "for-note"):
        if case == "list":
            expected = list(range(7))
        elif case == "filter":
            put(ui, "task.filter-status", "TODO")
            put(ui, "task.filter-priority", "HIGH")
            put(ui, "task.due-from", "2026-12-09")
            put(ui, "task.due-to", "2026-12-09")
            click(ui, "task.filter")
            expected = [0]
        elif case == "search":
            put(ui, "task.query", "REVIEW")
            click(ui, "task.search")
            expected = [0, 5, 6]
        elif case == "overdue":
            put(ui, "task.reference-date", "2026-12-10")
            click(ui, "task.overdue")
            expected = [0, 5]
        else:
            click(ui, "note.refresh")
            select(ui, "note", f1[0])
            click(ui, "note.tasks")
            assert ui.tabs.select() == str(ui.task_page)
            expected = [0, 1, 2]
        assert rows(ui, "task") == tuple(str(f2[i]) for i in expected)
        assert snapshot(database) == before
    elif case == "summary":
        put(ui, "task.reference-date", "2026-12-10")
        click(ui, "task.summary")
        text = ui.widgets["task.summary-result"].get("1.0", "end-1c")
        for value in ("TODO: 3", "IN_PROGRESS: 2", "DONE: 1", "CANCELLED: 1", "LOW: 2", "MEDIUM: 3", "HIGH: 2", "Overdue: 2"):
            assert value in text
        assert snapshot(database) == before
    else:
        action, field, value, index, expected = {
            "priority": ("priority", "priority", "LOW", 4, "LOW"),
            "due-date": ("due-date", "due-date", "2026-12-20", 6, "2026-12-20"),
            "clear-due": ("due-date", "due-date", "", 6, None),
            "status": ("status", "status", "DONE", 5, "DONE"),
            "link": ("link", "note-id", f1[1], 1, str(f1[1])),
            "unlink": ("unlink", "note-id", "", 1, None),
        }[case]
        put(ui, "task." + field, value)
        click(ui, "task." + ("apply-" + action if action in ("priority", "status", "due-date") else action))
        after = snapshot(database)
        assert after["tasks"][0][index] == expected
        assert after["notes"] == before["notes"] and after["tasks"][1:] == before["tasks"][1:]
        assert after["tasks"][0][0] == before["tasks"][0][0]
        assert after["tasks"][0][7] == before["tasks"][0][7]
        if case == "status":
            assert after["tasks"][0][9] == after["tasks"][0][8]


@pytest.mark.parametrize("field,value,button", [
    ("title", " ", "save"), ("due-date", "2026-02-30", "due-date"),
    ("note-id", str(UUID(int=999)), "link"), ("note-id", "bad", "link"),
    ("filter-priority", "URGENT", "filter"), ("status", "BLOCKED", "status"),
])
def test_task_rejections_preserve_state(ui, database, f2, field, value, button):
    task_open(ui, f2[0])
    before = snapshot(database)
    put(ui, "task." + field, value)
    click(ui, "task." + ("apply-" + button if button in ("status", "due-date") else button))
    assert ui.message.get().startswith("Error:")
    assert snapshot(database) == before


def test_new_note_clears_record_identity(ui, f1):
    click(ui, "note.refresh")
    select(ui, "note", f1[0])
    assert str(f1[0]) in ui.widgets["note.details"].get()
    click(ui, "note.new")
    assert ui.note_id is None and ui.widgets["note.details"].get() == ""


def test_source_navigation_and_missing_source_feedback(ui, f1, f2):
    task_open(ui, f2[0])
    click(ui, "task.source")
    assert ui.tabs.select() == str(ui.note_page)
    assert ui.widgets["note.title"].get() == "Research plan"
    task_open(ui, f2[4])
    click(ui, "task.source")
    assert "no source note" in ui.message.get()


def test_real_delete_dialog_cancel_then_confirm(ui, database, f1):
    click(ui, "note.refresh")
    select(ui, "note", f1[0])
    before = snapshot(database)
    root = ui.winfo_toplevel()
    for answer in ("no", "yes"):
        root.after(100, lambda choice=answer: root.tk.call(".__tk__messagebox." + choice, "invoke"))
        click(ui, "note.delete")
        if answer == "no":
            assert snapshot(database) == before
        else:
            assert snapshot(database)["notes"] == before["notes"][1:]


@pytest.mark.parametrize("audit_failure", [False, True])
def test_gui_storage_failure_rolls_back_and_shows_error(ui, database, f1, audit_failure):
    click(ui, "note.refresh")
    select(ui, "note", f1[0])
    before = snapshot(database)
    table = "audit_records" if audit_failure else "notes"
    operation = "INSERT" if audit_failure else "UPDATE"
    with sqlite3.connect(database) as connection:
        connection.execute(f"CREATE TRIGGER fail_gui BEFORE {operation} ON {table} BEGIN SELECT RAISE(FAIL, 'synthetic'); END")
    put(ui, "note.title", "Must roll back")
    click(ui, "note.save")
    assert ui.message.get().startswith("Error: local storage")
    assert snapshot(database) == before


def test_gui_audit_success_and_failure_has_private_metadata(ui, database):
    click(ui, "note.create")
    put(ui, "note.title", "PrivateTitleSentinel")
    click(ui, "note.create")
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        audit = [dict(row) for row in connection.execute("SELECT * FROM audit_records WHERE operation = 'create_note' ORDER BY rowid")]
    assert [row["outcome"] for row in audit] == ["FAILURE", "SUCCESS"]
    from datetime import datetime
    for row in audit:
        assert row["configuration"] == "GUI" and UUID(row["correlation_id"])
        assert datetime.fromisoformat(row["timestamp"]).utcoffset().total_seconds() == 0
        assert "PrivateTitleSentinel" not in repr(row)
    assert json.loads(audit[0]["entity_ids"]) == []
    assert json.loads(audit[1]["entity_ids"]) == [snapshot(database)["notes"][0][0]]


@pytest.mark.parametrize("button", ["save", "delete", "apply-priority", "apply-status", "apply-due-date", "link", "unlink"])
def test_unknown_task_after_external_delete_is_reported_without_other_changes(ui, database, f2, button):
    task_open(ui, f2[0])
    ui.confirm = lambda *args: True
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM tasks WHERE id = ?", (str(f2[0]),))
    before = snapshot(database)
    click(ui, "task." + button)
    assert "not found" in ui.message.get()
    assert snapshot(database) == before


def test_blank_tag_and_bad_range_rejected_and_empty_summary(ui, database):
    put(ui, "note.title", "Valid")
    put(ui, "note.tag", " ")
    click(ui, "note.tag-add")
    before = snapshot(database)
    click(ui, "note.create")
    assert "tags" in ui.message.get() and snapshot(database) == before
    put(ui, "task.due-from", "2026-12-11")
    put(ui, "task.due-to", "2026-12-09")
    click(ui, "task.filter")
    assert ui.message.get().startswith("Error:") and snapshot(database) == before
    click(ui, "task.summary")
    assert "Overdue: 0" in ui.widgets["task.summary-result"].get("1.0", "end-1c")


def test_real_launcher_enters_loop_and_closes(tmp_path, monkeypatch, ui):
    module = importlib.import_module("notesandtasks.gui")
    original = module.tk.Tk
    def timed_root():
        root = original()
        root.after(200, root.quit)
        return root
    monkeypatch.setattr(module.tk, "Tk", timed_root)
    database = tmp_path / "launched.sqlite3"
    assert module.main(["--db", str(database), "--timezone", "Europe/Kyiv"]) == 0
    assert snapshot(database) == {"notes": [], "tasks": []}


@pytest.mark.parametrize("button", ["save", "archive", "restore", "tag-add", "tag-remove", "delete", "tasks", "get"])
def test_unknown_note_actions_keep_other_records(ui, database, f1, f2, button):
    click(ui, "note.refresh")
    select(ui, "note", f1[3])
    put(ui, "note.tag", "valid")
    ui.confirm = lambda *args: True
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM notes WHERE id = ?", (str(f1[3]),))
    before = snapshot(database)
    if button == "get":
        select(ui, "note", f1[3])
    else:
        click(ui, "note." + button)
    assert "not found" in ui.message.get()
    assert snapshot(database) == before


def test_gui_completion_transition_and_deadline_replacement(ui, database, f2):
    task_open(ui, f2[0])
    for status in ("DONE", "DONE", "TODO", "IN_PROGRESS", "CANCELLED"):
        before = snapshot(database)
        put(ui, "task.status", status)
        click(ui, "task.apply-status")
        after = snapshot(database)
        row = after["tasks"][0]
        expected = before["tasks"][0][9] if status == before["tasks"][0][5] == "DONE" else row[8] if status == "DONE" else None
        assert row[5] == status and row[9] == expected
        assert after["notes"] == before["notes"] and after["tasks"][1:] == before["tasks"][1:]
    for deadline in ("2026-12-15", "2026-12-20", ""):
        put(ui, "task.due-date", deadline)
        click(ui, "task.apply-due-date")
        assert snapshot(database)["tasks"][0][6] == (deadline or None)


def test_refresh_failure_does_not_falsely_claim_committed_creation_was_unsaved(ui, database):
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TRIGGER fail_refresh BEFORE INSERT ON audit_records "
                           "WHEN NEW.operation = 'list_notes' BEGIN SELECT RAISE(FAIL, 'synthetic'); END")
    put(ui, "note.title", "Committed before refresh")
    click(ui, "note.create")
    assert len(snapshot(database)["notes"]) == 1
    assert ui.message.get().startswith("Error:")
    assert "not saved" not in ui.message.get()
