"""Autonomous MCP client: domain transport and trusted event controls only."""

from copy import deepcopy
from functools import partial
import math
from pathlib import Path
import sys
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import anyio
from jsonschema import Draft202012Validator
from mcp import types
from mcp.client.stdio import StdioServerParameters
from pydantic import ValidationError

from .mcp_agent_contract import CONTROL_METHOD, SESSION_KEY, ControlParams, ControlResult, validate_control_result
from .mcp_contract import CORRELATION_KEY, OUTCOME_SCHEMA
from .mcp_tools import MCPTools


def _error(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}


class AgentMCPTools(MCPTools):
    """An event owner must confirm completion before reporting durable success.

    Domain execute sends once to the authoritative server, including invalid
    proposals. prepare remains an optional pure schema check. Event controls
    use a separate RPC method and are never included in model schemas.
    """

    def __init__(self, database, *, calendar_timezone, enabled=False, dry_run=False,
                 max_attempts=2, timeout=10, session_timeout=300, trace_path=None):
        if type(enabled) is not bool or type(dry_run) is not bool:
            raise ValueError("enabled and dry_run must be booleans")
        if type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")
        if (type(session_timeout) not in (int, float) or not math.isfinite(session_timeout)
                or session_timeout <= 0):
            raise ValueError("session_timeout must be positive and finite")
        try:
            if not isinstance(calendar_timezone, str):
                raise ValueError("calendar_timezone must be a timezone name")
            ZoneInfo(calendar_timezone)
        except ZoneInfoNotFoundError:
            raise ValueError("calendar_timezone must name an available timezone") from None
        database = Path(database).resolve()
        args = ["-m", "notesandtasks.mcp_agent_server", "--db", str(database),
                "--timezone", calendar_timezone, "--enable", "--max-attempts", str(max_attempts),
                "--session-timeout", str(session_timeout),
                "--trace", str(trace_path or database.with_suffix(".agent-mcp.chat.jsonl"))]
        if dry_run:
            args.append("--dry-run")
        super().__init__(StdioServerParameters(command=sys.executable, args=args), timeout=timeout)
        self.enabled, self.dry_run = enabled, dry_run
        self.binding = None
        self.processing_status = None
        self.database, self.max_attempts = database, max_attempts
        self._options = dict(calendar_timezone=calendar_timezone, enabled=enabled, dry_run=dry_run,
            max_attempts=max_attempts, timeout=timeout, session_timeout=session_timeout, trace_path=trace_path)
        self._started = self._closed = self._closure_failed = False
        self._uncertain_event = None

    def __enter__(self):
        if self.enabled:
            super().__enter__()
            self._started = True
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        """Close once; a failed shutdown never becomes a confirmed fence."""
        self._alive = False
        if self._closure_failed:
            raise RuntimeError("MCP session closure was not confirmed")
        if self._closed or not self._started:
            self._closed = True
            return
        try:
            super().__exit__(None, None, None)
        except Exception:
            self._closure_failed = True
            raise
        self._closed = True
        self.binding = None

    def reconcile(self, event_id=None):
        """Read authoritative event state after old-session closure and lock fencing.

        This never replays a call or consumes an attempt. The fresh server must
        acquire the shared A5/A6 lock before it can inspect state.
        """
        if not self.enabled:
            return {"ok": True, "result": {"status": "DISABLED"}}
        try:
            identity = str(UUID(str(event_id or self._uncertain_event)))
            if self._uncertain_event is not None and identity != self._uncertain_event:
                raise ValueError("Foreign event identity")
        except (ValueError, TypeError, AttributeError):
            return _error("INVALID_ARGUMENT", "A matching event UUID is required for reconciliation.")
        unknown = _error("OUTCOME_UNKNOWN", "Authoritative event state is unavailable; no call was replayed.")
        try:
            self.close()
            if not self.database.is_file():
                return unknown
            with AgentMCPTools(self.database, **self._options) as inspector:
                response = inspector.control("state", event_id=identity)
            if not response["ok"]:
                return unknown
        except Exception:
            return unknown
        event = response["result"]
        completed = event["status"] == "COMPLETED"
        eligible = event["status"] in ("PENDING", "RUNNING")
        if completed:
            status = "COMPLETED"
        elif eligible:
            status = "ROLLED_BACK" if event["attempts"] else "NOT_STARTED"
        else:
            status = event["status"]
        return {"ok": True, "result": {"status": status, "event": event,
            "domain_effects_committed": completed,
            "retry_allowed": eligible and event["attempts"] < self.max_attempts}}

    def schemas(self):
        return super().schemas() if self.enabled else []

    async def _control(self, params):
        with anyio.fail_after(self.timeout):
            result = await self._client.session.send_request(
                types.Request(method=CONTROL_METHOD, params=params), ControlResult)
        validate_control_result(params, result.outcome, dry_run=self.dry_run)
        return deepcopy(result.outcome)

    def control(self, action, **arguments):
        if not self.enabled:
            return {"ok": True, "result": {"status": "DISABLED"}}
        if action in ("complete", "abort", "report") and "session" not in arguments:
            arguments["session"] = deepcopy(self.binding)
        try:
            params = ControlParams(action=action, **arguments)
        except ValidationError:
            return _error("INVALID_ARGUMENT", "Control arguments do not match the declared contract.")
        if not self._alive:
            return _error("MCP_UNAVAILABLE", "MCP session is unavailable; no call was sent.")
        try:
            outcome = self._portal.call(self._control, params)
        except Exception:
            self._alive = False
            self.processing_status = None
            self._uncertain_event = (str(params.event_id) if action == "begin" else
                                     self.binding["event_id"] if self.binding else self._uncertain_event)
            return _error("OUTCOME_UNKNOWN", "Control response unavailable or invalid; no call was replayed. Inspect durable state after closing the session.")
        if outcome["ok"]:
            if action == "begin":
                self.binding = deepcopy(outcome["result"]["session"])
            elif action in ("complete", "abort", "report"):
                self.binding = None
        return outcome

    async def _domain(self, name, arguments, correlation):
        with anyio.fail_after(self.timeout):
            result = await self._client.session.call_tool(name, arguments,
                meta={SESSION_KEY: deepcopy(self.binding), CORRELATION_KEY: correlation})
        outcome = result.structured_content
        Draft202012Validator(OUTCOME_SCHEMA).validate(outcome)
        if result.is_error != (not outcome["ok"]):
            raise ValueError("Inconsistent MCP outcome")
        self.processing_status = (result.meta or {}).get("processing_status")
        if outcome["ok"] and self.processing_status != ("DRY_RUN" if self.dry_run else "PROVISIONAL"):
            raise ValueError("Missing provisional event marker")
        if outcome["ok"] or outcome.get("error", {}).get("code") == "DRY_RUN":
            meta = result.meta or {}
            if (meta.get("event_id") != self.binding["event_id"]
                    or type(meta.get("attempt")) is not int or meta["attempt"] != self.binding["attempt"]
                    or meta.get("correlation_id") != self.binding["correlation_id"]):
                raise ValueError("Foreign event outcome")
        return deepcopy(outcome)

    def execute(self, name, arguments, *, context=None):
        if not self.enabled:
            return _error("DISABLED", "Autonomous execution is disabled.")
        if not self._alive:
            return _error("MCP_UNAVAILABLE", "MCP session is unavailable; no call was sent.")
        if self.binding is None:
            return _error("INVALID_SESSION", "Begin an eligible event before domain calls.")
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return _error("INVALID_ARGUMENT", "Tool name and arguments must be a string and object.")
        correlation = str(context.correlation_id) if context else self.binding["correlation_id"]
        self.processing_status = None
        try:
            return self._portal.call(partial(self._domain, name, deepcopy(arguments), correlation))
        except Exception:
            self._alive = False
            self.processing_status = None
            self._uncertain_event = self.binding["event_id"]
            return _error("OUTCOME_UNKNOWN", "MCP response unavailable or invalid; no call was replayed. Inspect durable state after closing the session.")
