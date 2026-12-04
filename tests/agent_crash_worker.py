"""Synthetic process-death injection after task writes, before event commit."""

import os
from pathlib import Path
import sys

from notesandtasks.agent import Agent
from tests.test_chatbot import Scripted, assistant
from tests.test_agent_workflows import extraction


database, source, maximum = sys.argv[1:]
with Agent(Path(database),calendar_timezone="Europe/Kyiv",provider=Scripted(extraction(source),assistant()),
           enabled=True,max_attempts=int(maximum)) as worker:
    worker.store._connection.create_function("injected_agent_crash",0,lambda:os._exit(87))
    worker.store._connection.execute("CREATE TRIGGER crash_before_completion BEFORE UPDATE OF status ON events WHEN NEW.status='COMPLETED' BEGIN SELECT injected_agent_crash(); END")
    worker.run_pending()
raise AssertionError("Crash injection was not reached")
