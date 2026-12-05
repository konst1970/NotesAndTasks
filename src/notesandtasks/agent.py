"""Explicitly enabled, headless processing of durable note-created events."""

from dataclasses import dataclass, replace
import fcntl
import json
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .agent_execution import AgentExecution
from .agent_planner import AgentPlanner, PlanningStopped as _Stop, SYSTEM
from .common import utc_now
from .direct_tools import DirectTools
from .events import EventStore
from .notes import NotesService
from .providers import Provider
from .tasks import TasksService
from .tool_backend import ToolBackend


@dataclass(frozen=True)
class RunResult:
    status: str
    events: tuple = ()


@dataclass(frozen=True)
class EventResult:
    event_id: str
    status: str
    correlation_id: str | None
    attempts: int | None
    message: str
    results: tuple = ()
    error: dict | None = None
    proposal: tuple = ()


class AgentStorageError(RuntimeError):
    """Event/audit storage was unavailable; inspect durable event state before retry."""


class Agent:
    """No autonomous provider or tool execution until explicitly enabled."""

    def __init__(self, database, *, calendar_timezone, provider: Provider,
                 enabled=False, dry_run=False, max_attempts=2, max_steps=8, clock=utc_now):
        if type(enabled) is not bool or type(dry_run) is not bool:
            raise ValueError("enabled and dry_run must be booleans")
        for name, value in (("max_attempts", max_attempts), ("max_steps", max_steps)):
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        try:
            if not isinstance(calendar_timezone,str):
                raise ValueError("calendar_timezone must be a timezone name")
            ZoneInfo(calendar_timezone)
        except ZoneInfoNotFoundError:
            raise ValueError("calendar_timezone must name an available timezone") from None
        self.database, self.calendar_timezone = Path(database).resolve(), calendar_timezone
        self.provider, self.enabled, self.dry_run = provider, enabled, dry_run
        self.max_attempts, self.max_steps, self.clock = max_attempts, max_steps, clock
        self.store = None
        self._lock = None

    def __enter__(self):
        if self.enabled:
            self._open()
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            if self.store is not None:
                self.store.close()
        finally:
            self.store = None
            if self._lock is not None:
                fcntl.flock(self._lock,fcntl.LOCK_UN)
                self._lock.close()
                self._lock = None

    def _open(self):
        if self.store is not None:
            return True
        lock = self.database.with_name(self.database.name+".agent.lock").open("a")
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            return False
        self._lock=lock
        try:
            self.store = EventStore(self.database,clock=self.clock,audit_clock=self.clock)
            self.notes = NotesService(self.database,clock=self.clock,audit_clock=self.clock,connection=self.store._connection)
            self.tasks = TasksService(self.database,calendar_timezone=self.calendar_timezone,clock=self.clock,
                                      audit_clock=self.clock,connection=self.store._connection)
            self.tools: ToolBackend = DirectTools(self.notes,self.tasks)
            return True
        except BaseException:
            self.close()
            raise

    def run_pending(self, *, event_id: UUID | None = None):
        if event_id is not None and not isinstance(event_id,UUID):
            raise ValueError("event_id must be a UUID")
        if not self.enabled:
            return RunResult("DISABLED")
        if not self._open():
            return RunResult("BUSY")
        try:
            pending = [str(event_id)] if event_id is not None else self.store.pending()
            return RunResult("PROCESSED",tuple(self._process(event) for event in pending))
        except (sqlite3.Error,OSError):
            raise AgentStorageError("Agent event or audit storage is unavailable; inspect persistent state before retrying.") from None

    def _process(self, event_id):
        previous = self.store.state(event_id)
        if previous is None:
            return EventResult(event_id,"SKIPPED",str(uuid4()),0,"Unknown event; no operations executed.",
                               error={"code":"NOT_FOUND","message":"Event not found."})
        if previous.status not in ("PENDING","RUNNING"):
            recorded_error=({"code":previous.error_code,"message":"Previously recorded failure; no operations were replayed."}
                            if previous.error_code else None)
            return EventResult(previous.id,previous.status,previous.correlation_id or str(uuid4()),previous.attempts,
                               f"Event already {previous.status}; no operations executed.",error=recorded_error)
        if not self.dry_run and previous.attempts >= self.max_attempts:
            with self.store.transaction():
                self.store.finish(previous.id,"FAILED","ATTEMPT_LIMIT")
                self.store.record(previous,"event","N/A","FAILURE",status="FAILED",error_code="ATTEMPT_LIMIT")
            return EventResult(previous.id,"FAILED",previous.correlation_id,previous.attempts,
                               "Attempt limit reached; no operations executed.",
                               error={"code":"ATTEMPT_LIMIT","message":"The finite event attempt budget is exhausted."})
        state = (replace(previous,correlation_id=str(uuid4())) if self.dry_run
                 else self.store.claim(event_id))
        execution = AgentExecution(self.tools, state, dry_run=self.dry_run)
        results = execution.results
        error=None
        status="DRY_RUN" if self.dry_run else "COMPLETED"
        try:
            with self.store.transaction():
                if self.dry_run:
                    self.store.record(state,"event","N/A","START",status="DRY_RUN")
                source = execution.execute("get_note", {"note_id":state.note_id})
                AgentPlanner(self.provider, self.tools, max_steps=self.max_steps).run(
                    event_id=state.id, note_id=state.note_id, source=source,
                    execute=execution.execute)
                execution.journal(self.store,status)
                if not self.dry_run:
                    self.store.finish(state.id,"COMPLETED")
        except _Stop as stop:
            status = ("SKIPPED" if stop.code == "NOT_FOUND" and len(results)==1 else stop.status)
            if (not self.dry_run and stop.code in ("PROVIDER_ERROR","OPERATIONAL_ERROR","AUDIT_ERROR")
                    and state.attempts < self.max_attempts):
                status = "RETRY_PENDING"
            error={"code":stop.code,"message":"Event processing stopped; no task effects were committed."}
            for item in results:
                if item["tool"] == "create_task" and item["outcome"]["ok"]:
                    item["outcome"]={"ok":False,"error":{"code":"ROLLED_BACK","message":"Event transaction rolled back."}}
            with self.store.transaction():
                if not self.dry_run:
                    self.store.finish(state.id,"PENDING" if status=="RETRY_PENDING" else status,stop.code)
                execution.journal(self.store,status,stop.code)
        committed = sum(item["tool"]=="create_task" and item["outcome"]["ok"] for item in results)
        return EventResult(state.id,status,state.correlation_id,state.attempts,
                           f"{committed} committed task creations; event status {status}.",tuple(results),error,tuple(execution.proposals))



def main(argv=None):
    """One headless pass over persisted events; no input or conversational session."""
    import argparse
    import sys
    from .direct_tools import plain
    from .providers import OllamaProvider

    parser=argparse.ArgumentParser(description="Disabled-by-default local UI-less agent using direct application tools.")
    parser.add_argument("--db",type=Path,required=True)
    parser.add_argument("--timezone",required=True)
    parser.add_argument("--enable",action="store_true",help="Explicitly enable the read/linked-create policy.")
    parser.add_argument("--dry-run",action="store_true",help="Preview without mutations or live attempt consumption.")
    parser.add_argument("--max-attempts",type=int,default=2)
    parser.add_argument("--max-steps",type=int,default=8)
    parser.add_argument("--event-id",type=UUID,help="Process or replay one durable event.")
    parser.add_argument("--model",help="Exact installed local Ollama model; required with --enable.")
    parser.add_argument("--base-url",default="http://127.0.0.1:11434")
    parser.add_argument("--timeout",type=float,default=60)
    parser.add_argument("--json",action="store_true")
    arguments=parser.parse_args(argv)
    try:
        if arguments.enable and not arguments.model:
            raise ValueError("An installed local model is required when enabling the agent")
        provider=(OllamaProvider(arguments.model,base_url=arguments.base_url,timeout=arguments.timeout)
                  if arguments.model else None)
        with Agent(arguments.db,calendar_timezone=arguments.timezone,provider=provider,
                   enabled=arguments.enable,dry_run=arguments.dry_run,max_attempts=arguments.max_attempts,
                   max_steps=arguments.max_steps) as worker:
            result=worker.run_pending(event_id=arguments.event_id)
        if arguments.json:
            print(json.dumps(plain(result),ensure_ascii=False))
        else:
            print("Agent status: "+result.status)
            for event in result.events:
                print(f"Event {event.event_id} {event.status}: {event.message}")
                if event.error:
                    print(f"Error [{event.error['code']}]: {event.error['message']}")
                if event.proposal:
                    print("Proposed only: "+json.dumps(event.proposal,ensure_ascii=False,indent=2))
        return 1 if result.status=="BUSY" or any(event.error for event in result.events) else 0
    except ValueError as error:
        print(f"Invalid agent configuration: {error}",file=sys.stderr)
        return 2
    except (AgentStorageError,sqlite3.Error,OSError):
        print("Agent event, lock or audit storage is unavailable; inspect durable state before retrying.",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
