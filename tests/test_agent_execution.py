"""One trusted execution policy for direct and MCP autonomous event owners."""

import importlib
from uuid import uuid4

import pytest

from notesandtasks.agent_planner import PlanningStopped
from notesandtasks.direct_tools import DirectTools
from notesandtasks.events import EventState, EventStore
from notesandtasks.notes import CreateNote, NotesService
from notesandtasks.tasks import TasksService
from tests.test_tasks import snapshot


@pytest.mark.parametrize("configuration", ["AGENT", "AGENT_MCP"])
def test_shared_executor_obeys_policy_evidence_defaults_and_audit(tmp_path, configuration):
    """TC-A03/05, TC-AM02 foundation: one executor governs either event owner."""
    execution_type = importlib.import_module("notesandtasks.agent_execution").AgentExecution
    database = tmp_path / "synthetic.sqlite3"
    notes = NotesService(database)
    tasks = TasksService(database, calendar_timezone="Europe/Kyiv")
    try:
        note = notes.create_note(CreateNote(title="Source", content="Submit the article."))
        state = EventState(str(uuid4()), str(note.id), "RUNNING", 1, str(uuid4()), None)
        executor = execution_type(DirectTools(notes, tasks), state, configuration=configuration)
        executor.execute("get_note", {"note_id": str(note.id)})
        created = executor.execute("create_task", {"title": "Submit the article", "note_id": str(note.id)})
        assert created["ok"] and created["result"]["priority"] == "MEDIUM"
        assert created["result"]["due_date"] is None and created["result"]["note_id"] == str(note.id)
        before = snapshot(database)
        for name, arguments, code in [
            ("delete_note", {"note_id": str(note.id)}, "POLICY_DENIED"),
            ("create_task", {"title": "Submit the article"}, "POLICY_DENIED"),
            ("create_task", {"title": "Unsupported", "note_id": str(note.id)}, "UNSUPPORTED_TASK"),
        ]:
            with pytest.raises(PlanningStopped) as error:
                executor.execute(name, arguments)
            assert error.value.code == code
        assert snapshot(database) == before
        import sqlite3
        with sqlite3.connect(database) as connection:
            assert connection.execute("SELECT configuration FROM audit_records WHERE operation='create_task'").fetchall() == [(configuration,)]
        assert len(executor.results) == 2 and len(executor.records) == 5
    finally:
        tasks.close()
        notes.close()


def test_event_journal_can_identify_a6_without_changing_a5_default(tmp_path):
    """TC-AM08 foundation: persistent event evidence distinguishes A5 and A6."""
    database = tmp_path / "synthetic.sqlite3"
    notes = NotesService(database)
    notes.create_note(CreateNote(title="Synthetic"))
    notes.close()
    import sqlite3
    for configuration in ("AGENT", "AGENT_MCP"):
        store = EventStore(database, configuration=configuration)
        try:
            state = store.state(store.pending()[0])
            from dataclasses import replace
            store.record(replace(state, correlation_id=str(uuid4())), "event", "N/A", "START")
            store._connection.commit()
        finally:
            store.close()
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT configuration FROM agent_records").fetchall() == [("AGENT",), ("AGENT_MCP",)]
