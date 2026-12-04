"""Autonomous configuration and durable event lifecycle on synthetic data."""

import importlib
import sqlite3

import pytest

from tests.test_chatbot import Scripted, assistant, call
from tests.test_chatbot_workflows import F3, F4
from tests.test_events import note_api, notes, event_rows
from tests.test_tasks import clock, database, snapshot


def agent_module():
    return importlib.import_module("notesandtasks.agent")


def make_agent(database, provider, clock, **options):
    return agent_module().Agent(database, calendar_timezone="Europe/Kyiv", provider=provider,
                                clock=clock, **options)


def test_default_disabled_preserves_pending_event_and_domain(notes, note_api, database, clock):
    """TC-A01: no provider or tools execute merely because a note was created."""
    notes.create_note(note_api.CreateNote(title="Article preparation", content=F3))
    before, events = snapshot(database), event_rows(database)
    provider = Scripted()
    with make_agent(database, provider, clock) as worker:
        result = worker.run_pending()
        assert result.status == "DISABLED" and result.events == ()
    assert provider.requests == []
    assert snapshot(database) == before and event_rows(database) == events


@pytest.mark.parametrize("options", [
    {"enabled": "yes"}, {"max_attempts": 0}, {"max_attempts": True},
    {"max_attempts": 1.5}, {"max_steps": 0}, {"dry_run": "yes"},
])
def test_invalid_agent_configuration_is_rejected_before_storage(tmp_path, clock, options):
    database = tmp_path/"not-created.db"
    with pytest.raises(ValueError):
        make_agent(database, Scripted(), clock, **options)
    assert not database.exists()
