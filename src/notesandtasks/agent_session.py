"""Server-owned autonomous event unit; domain calls use the shared executor."""

from copy import deepcopy
from dataclasses import replace
import fcntl
import math
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from .agent import EventResult
from .agent_execution import AgentExecution
from .agent_planner import PlanningStopped
from .common import utc_now
from .direct_tools import DirectTools, plain
from .events import EventStore
from .notes import NotesService
from .tasks import TasksService


def failure(code, message="Autonomous event request was rejected."):
    return {"ok": False, "error": {"code": code, "message": message}}


class WorkerBusy(RuntimeError):
    """Another direct or MCP worker owns the database agent lock."""


class EventSession:
    """Own a durable claim and one provisional service transaction at a time."""

    def __init__(self, database, *, calendar_timezone, dry_run=False, max_attempts=2,
                 session_timeout=300, clock=utc_now):
        if (type(session_timeout) not in (int, float) or not math.isfinite(session_timeout)
                or session_timeout <= 0):
            raise ValueError("session_timeout must be positive and finite")
        self.session_timeout = session_timeout
        self.database = Path(database).resolve()
        self.dry_run, self.max_attempts = dry_run, max_attempts
        self.active = self.transaction = self.execution = self.last_result = None
        self.last_binding = None
        self.store = self.lock = None
        self.touched = time.monotonic()
        try:
            self.lock = self.database.with_name(self.database.name + ".agent.lock").open("a")
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise WorkerBusy("Autonomous worker is busy.") from None
            self.store = EventStore(self.database, configuration="AGENT_MCP", clock=clock, audit_clock=clock)
            options = dict(connection=self.store._connection, clock=clock, audit_clock=clock)
            self.notes = NotesService(self.database, **options)
            self.tasks = TasksService(self.database, calendar_timezone=calendar_timezone, **options)
            self.tools = DirectTools(self.notes, self.tasks)
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            if self.active is not None:
                self.abort(PlanningStopped("OPERATIONAL_ERROR"))
        finally:
            try:
                if self.store is not None:
                    self.store.close()
            finally:
                self.active = self.transaction = None
                self.store = None
                if self.lock is not None:
                    self.lock.close()  # Closing the owning descriptor releases flock.
                    self.lock = None

    def pending(self):
        return {"ok": True, "result": [plain(self.store.state(event)) for event in self.store.pending()]}

    def state(self, event_id):
        state = self.store.state(event_id)
        return {"ok": True, "result": plain(state)} if state else failure("NOT_FOUND")

    def begin(self, event_id):
        if self.active is not None:
            return failure("SESSION_ACTIVE")
        previous = self.store.state(event_id)
        if previous is None:
            return failure("NOT_FOUND")
        if previous.status not in ("PENDING", "RUNNING"):
            return {"ok": True, "result": {"status": previous.status, "session": None, "event": plain(previous)}}
        if not self.dry_run and previous.attempts >= self.max_attempts:
            with self.store.transaction():
                self.store.finish(previous.id, "FAILED", "ATTEMPT_LIMIT")
                self.store.record(previous, "event", "N/A", "FAILURE", status="FAILED", error_code="ATTEMPT_LIMIT")
            return failure("ATTEMPT_LIMIT")
        state = replace(previous, correlation_id=str(uuid4())) if self.dry_run else self.store.claim(previous.id)
        self.active = {"event_id": state.id, "attempt": state.attempts,
                       "correlation_id": state.correlation_id, "token": str(uuid4())}
        self.last_binding, self.last_result = deepcopy(self.active), None
        self.execution = AgentExecution(self.tools, state, dry_run=self.dry_run, configuration="AGENT_MCP")
        self.transaction = self.store.transaction()
        self.transaction.__enter__()
        if self.dry_run:
            self.store.record(state, "event", "N/A", "START", status="DRY_RUN")
        self.touched = time.monotonic()
        return {"ok": True, "result": {"status": "DRY_RUN" if self.dry_run else "RUNNING",
                "session": deepcopy(self.active), "note_id": state.note_id, "dry_run": self.dry_run}}

    def valid(self, binding):
        if self.expire():
            return False
        return self._matches(binding, self.active)

    @staticmethod
    def _matches(binding, expected):
        return (expected is not None and isinstance(binding, dict)
                and set(binding) == set(expected) and type(binding.get("attempt")) is int
                and all(type(binding.get(key)) is str for key in ("event_id", "correlation_id", "token"))
                and binding == expected)

    def report(self, binding):
        """Read an ended session's actual result without claiming or mutating it."""
        if self.active is not None or self.last_result is None or not self._matches(binding, self.last_binding):
            return failure("INVALID_SESSION")
        return {"ok": True, "result": plain(self.last_result)}

    def expire(self):
        """Enforce the deadline at authorization as well as during idle periods."""
        if self.active is not None and time.monotonic() - self.touched >= self.session_timeout:
            self.abort(PlanningStopped("OPERATIONAL_ERROR"))
            return True
        return False

    def call(self, name, arguments, binding):
        if not self.valid(binding):
            return failure("INVALID_SESSION")
        self.touched = time.monotonic()
        try:
            if not isinstance(arguments, dict):
                raise PlanningStopped("INVALID_ARGUMENT")
            return self.execution.execute(name, arguments)
        except PlanningStopped as stop:
            self.abort(stop)
            return failure(stop.code, "Event processing stopped; no task effects were committed.")

    def _result(self, status, error=None):
        execution = self.execution
        state = execution.state
        committed = sum(item["tool"] == "create_task" and item["outcome"]["ok"]
                        for item in execution.results) if status == "COMPLETED" else 0
        return EventResult(state.id, status, state.correlation_id, state.attempts,
            f"{committed} committed task creations; event status {status}.",
            tuple(deepcopy(execution.results)), error, tuple(deepcopy(execution.proposals)))

    def complete(self, binding):
        if not self.valid(binding):
            return failure("INVALID_SESSION")
        status = "DRY_RUN" if self.dry_run else "COMPLETED"
        try:
            self.execution.journal(self.store, status)
            if not self.dry_run:
                self.store.finish(self.execution.state.id, "COMPLETED")
            transaction, self.transaction = self.transaction, None
            transaction.__exit__(None, None, None)
        except (sqlite3.Error, OSError):
            return self.abort(PlanningStopped("OPERATIONAL_ERROR"))
        self.last_result = self._result(status)
        self.active = None
        return {"ok": True, "result": plain(self.last_result)}

    def abort(self, stop):
        if self.active is None:
            return failure("INVALID_SESSION")
        if self.transaction is not None:
            transaction, self.transaction = self.transaction, None
            transaction.__exit__(type(stop), stop, None)
        if self.store._connection.in_transaction:
            raise sqlite3.OperationalError("Event transaction closure was not confirmed")
        execution = self.execution
        state = execution.state
        # A commit can succeed before its acknowledgement raises an exception.
        # Recovery must inspect durable state before changing status or audit.
        durable = self.store.state(state.id)
        if durable is None:
            raise sqlite3.OperationalError("Authoritative event state is unavailable")
        if durable.status == "COMPLETED":
            self.last_result = self._result("COMPLETED")
            self.active = None
            return {"ok": True, "result": plain(self.last_result)}
        status = "SKIPPED" if stop.code == "NOT_FOUND" and len(execution.results) == 1 else stop.status
        if (not self.dry_run and stop.code in ("PROVIDER_ERROR", "OPERATIONAL_ERROR", "AUDIT_ERROR")
                and state.attempts < self.max_attempts):
            status = "RETRY_PENDING"
        for item in execution.results:
            if item["tool"] == "create_task" and item["outcome"]["ok"]:
                item["outcome"] = failure("ROLLED_BACK", "Event transaction rolled back.")
        try:
            with self.store.transaction():
                if not self.dry_run:
                    self.store.finish(state.id, "PENDING" if status == "RETRY_PENDING" else status, stop.code)
                execution.journal(self.store, status, stop.code)
        finally:
            self.active = None
        self.last_result = self._result(status, {"code": stop.code,
            "message": "Event processing stopped; no task effects were committed."})
        return {"ok": True, "result": plain(self.last_result)}
