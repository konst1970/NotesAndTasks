"""One-pass headless controller; the local MCP server owns every domain effect."""

from copy import deepcopy
import fcntl
import math
from pathlib import Path
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .agent import EventResult, RunResult
from .agent_planner import AgentPlanner, PlanningStopped
from .providers import Provider


class MCPAgentError(RuntimeError):
    """Sanitized lifecycle failure; no persistent outcome may be inferred."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class MCPAgent:
    """Use trusted event controls and the shared planner, with no direct fallback."""

    def __init__(self, database, *, calendar_timezone, provider: Provider,
                 enabled=False, dry_run=False, max_attempts=2, max_steps=8,
                 mcp_timeout=10, session_timeout=300, trace_path=None):
        if type(enabled) is not bool or type(dry_run) is not bool:
            raise ValueError("enabled and dry_run must be booleans")
        for name, value in (("max_attempts", max_attempts), ("max_steps", max_steps)):
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        for name, value in (("mcp_timeout", mcp_timeout), ("session_timeout", session_timeout)):
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be positive and finite")
        try:
            if not isinstance(calendar_timezone, str):
                raise ValueError("calendar_timezone must be a timezone name")
            ZoneInfo(calendar_timezone)
        except ZoneInfoNotFoundError:
            raise ValueError("calendar_timezone must name an available timezone") from None
        self.database = Path(database).resolve()
        self.provider, self.enabled, self.max_steps = provider, enabled, max_steps
        self.options = dict(calendar_timezone=calendar_timezone, enabled=enabled, dry_run=dry_run,
            max_attempts=max_attempts, timeout=mcp_timeout, session_timeout=session_timeout, trace_path=trace_path)
        self.tools = None
        self._interrupted = False
        self._closure_failed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._closure_failed:
            raise MCPAgentError("OUTCOME_UNKNOWN", "MCP shutdown was not confirmed; outcome unknown. Inspect durable state before retrying.")
        if self.tools is not None:
            try:
                self.tools.close()
            except Exception:
                self._closure_failed = True
                raise MCPAgentError("OUTCOME_UNKNOWN", "MCP shutdown was not confirmed; outcome unknown. Inspect durable state before retrying.") from None
            self.tools = None

    def _new_tools(self):
        # Optional MCP dependencies are not needed for import, help or disabled use.
        from .mcp_agent_tools import AgentMCPTools
        return AgentMCPTools(self.database, **self.options)

    def _worker_busy(self):
        """Classify failed startup only; this probe never opens domain storage."""
        with self.database.with_name(self.database.name + ".agent.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(lock, fcntl.LOCK_UN)
        return False

    def _open(self):
        if self._closure_failed:
            raise MCPAgentError("OUTCOME_UNKNOWN", "Prior MCP shutdown was not confirmed; outcome unknown. Start no new work before fencing it.")
        if self.tools is not None:
            return True
        try:
            remote = self._new_tools()
            remote.__enter__()
        except ImportError:
            raise MCPAgentError("MCP_UNAVAILABLE", "MCP support is unavailable; install the MCP extra to enable A6.") from None
        except (RuntimeError, OSError):
            try:
                if self._worker_busy():
                    return False
            except OSError:
                pass
            raise MCPAgentError("MCP_UNAVAILABLE", "MCP event, lock, audit storage or protocol session is unavailable.") from None
        self.tools = remote
        return True

    def run_pending(self, *, event_id: UUID | None = None):
        if event_id is not None and not isinstance(event_id, UUID):
            raise ValueError("event_id must be a UUID")
        if not self.enabled:
            return RunResult("DISABLED")
        if not self._open():
            return RunResult("BUSY")
        if event_id is None:
            queue = self.tools.control("pending")
            if not queue["ok"]:
                raise MCPAgentError("OUTCOME_UNKNOWN", "MCP event discovery is unavailable; outcome unknown. No event was replayed.")
            pending = [row["id"] for row in queue["result"]]
        else:
            pending = [str(event_id)]
        self._interrupted = False
        results = []
        for identity in pending:
            results.append(self._process(identity))
            if self._interrupted:
                break
        status = "INTERRUPTED" if len(results) < len(pending) else "PROCESSED"
        return RunResult(status, tuple(results))

    @staticmethod
    def _report(value):
        return EventResult(**{**value, "results": tuple(value["results"]), "proposal": tuple(value["proposal"])})

    @staticmethod
    def _terminal(state):
        code = state["error_code"]
        return EventResult(state["id"], state["status"], state["correlation_id"] or str(uuid4()), state["attempts"],
            f"Event already {state['status']}; no operations executed.",
            error={"code": code, "message": "Previously recorded failure; no operations were replayed."} if code else None)

    def _resolve(self, event_id, binding, results):
        """Fence and inspect once; never replay a call or the current event."""
        self._interrupted = True
        response = self.tools.reconcile(event_id)
        if response["ok"]:
            resolved = response["result"]
            state, status = resolved["event"], resolved["status"]
            correlation, attempts = state["correlation_id"], state["attempts"]
            code = None if status == "COMPLETED" else state["error_code"] or status
            message = f"Event outcome {status} confirmed by fenced durable state; no calls were replayed."
        else:
            status, code = "OUTCOME_UNKNOWN", "OUTCOME_UNKNOWN"
            correlation = binding["correlation_id"] if binding else None
            attempts = binding["attempt"] if binding else None
            message = "Authoritative event state is unavailable; outcome unknown. No calls were replayed."
        settled = deepcopy(results)
        if status != "COMPLETED":
            for row in settled:
                if row["tool"] == "create_task" and (row["outcome"]["ok"] or row["outcome"]["error"]["code"] == "OUTCOME_UNKNOWN"):
                    row["outcome"] = {"ok": False, "error": {"code": "OUTCOME_UNKNOWN" if status == "OUTCOME_UNKNOWN" else "ROLLED_BACK", "message": message}}
        return EventResult(event_id, status, correlation, attempts, message, tuple(settled),
            {"code": code, "message": message} if code else None)

    def _finish(self, outcome, event_id, binding, results):
        return self._report(outcome["result"]) if outcome["ok"] else self._resolve(event_id, binding, results)

    def _process(self, event_id):
        begun = self.tools.control("begin", event_id=event_id)
        if not begun["ok"]:
            code = begun["error"]["code"]
            if code == "NOT_FOUND":
                return EventResult(event_id, "SKIPPED", str(uuid4()), 0, "Unknown event; no operations executed.",
                    error={"code": code, "message": "Event not found."})
            if code == "ATTEMPT_LIMIT":
                state = self.tools.control("state", event_id=event_id)
                if state["ok"]:
                    return self._terminal(state["result"])
            return self._resolve(event_id, None, [])
        value = begun["result"]
        if value["session"] is None:
            return self._terminal(value["event"])
        binding, note_id = deepcopy(value["session"]), value["note_id"]
        results, domain_failed = [], False

        def execute(name, arguments):
            nonlocal domain_failed
            outcome = self.tools.execute(name, arguments)
            results.append({"tool": name, "outcome": outcome})
            if not outcome["ok"] and outcome["error"]["code"] != "DRY_RUN":
                domain_failed = True
                raise PlanningStopped(outcome["error"]["code"])
            return outcome

        try:
            source = execute("get_note", {"note_id": note_id})
            AgentPlanner(self.provider, self.tools, max_steps=self.max_steps).run(
                event_id=event_id, note_id=note_id, source=source, execute=execute)
        except PlanningStopped as stop:
            if stop.code in ("OUTCOME_UNKNOWN", "MCP_UNAVAILABLE"):
                return self._resolve(event_id, binding, results)
            final = (self.tools.control("report") if domain_failed else
                     self.tools.control("abort", error_code=stop.code))
            return self._finish(final, event_id, binding, results)
        final = self.tools.control("complete")
        if not final["ok"] and final["error"]["code"] == "INVALID_SESSION":
            final = self.tools.control("report")  # An idle deadline may already have aborted it.
        return self._finish(final, event_id, binding, results)


def main(argv=None):
    """Process one durable event pass without reading interactive input."""
    import argparse
    import json
    import sys
    from .direct_tools import plain
    from .providers import OllamaProvider

    parser = argparse.ArgumentParser(description="Disabled-by-default local UI-less agent using real stdio MCP and server policy.")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--timezone", required=True)
    parser.add_argument("--enable", action="store_true", help="Explicitly enable the read/linked-create policy.")
    parser.add_argument("--dry-run", action="store_true", help="Preview without mutations or live attempt consumption.")
    parser.add_argument("--max-attempts", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--event-id", type=UUID, help="Process or replay one durable event.")
    parser.add_argument("--model", help="Exact installed local Ollama model; required with --enable.")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434", help="Loopback Ollama origin.")
    parser.add_argument("--timeout", type=float, default=60, help="Provider timeout in seconds.")
    parser.add_argument("--mcp-timeout", type=float, default=10, help="Local protocol timeout in seconds.")
    parser.add_argument("--session-timeout", type=float, default=300, help="Server-side idle event-session deadline in seconds.")
    parser.add_argument("--protocol-trace", type=Path, help="Server metadata JSONL; defaults to DB basename.agent-mcp.chat.jsonl.")
    parser.add_argument("--json", action="store_true")
    arguments = parser.parse_args(argv)
    try:
        if not math.isfinite(arguments.timeout) or arguments.timeout <= 0:
            raise ValueError("timeout must be positive and finite")
        if arguments.enable and not arguments.model:
            raise ValueError("An installed local model is required when enabling the agent")
        worker = MCPAgent(arguments.db, calendar_timezone=arguments.timezone, provider=None,
            enabled=arguments.enable, dry_run=arguments.dry_run, max_attempts=arguments.max_attempts,
            max_steps=arguments.max_steps, mcp_timeout=arguments.mcp_timeout,
            session_timeout=arguments.session_timeout, trace_path=arguments.protocol_trace)
        if arguments.enable:
            worker.provider = OllamaProvider(arguments.model, base_url=arguments.base_url, timeout=arguments.timeout)
        with worker:
            result = worker.run_pending(event_id=arguments.event_id)
        if arguments.json:
            print(json.dumps(plain(result), ensure_ascii=False))
        else:
            print("Agent status: " + result.status)
            for event in result.events:
                print(f"Event {event.event_id} {event.status}: {event.message}")
                if event.error:
                    print(f"Error [{event.error['code']}]: {event.error['message']}")
                if event.proposal:
                    print("Proposed only: " + json.dumps(event.proposal, ensure_ascii=False, indent=2))
        return 1 if result.status in ("BUSY", "INTERRUPTED") or any(event.error for event in result.events) else 0
    except ValueError as error:
        print(f"Invalid MCP agent configuration: {error}", file=sys.stderr)
        return 2
    except MCPAgentError as error:
        print(f"MCP agent error [{error.code}]: {error}", file=sys.stderr)
        return 1
    except OSError:
        print("MCP agent storage or protocol session is unavailable; inspect durable state before retrying.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
