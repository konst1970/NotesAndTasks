"""Dedicated local MCP boundary with authoritative autonomous authorization."""

import argparse
import json
import math
from pathlib import Path
import sqlite3
import sys
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import anyio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations

from .agent_planner import PlanningStopped
from .agent_session import EventSession, WorkerBusy, failure
from .chatbot import Trace
from .mcp_agent_contract import CONTROL_METHOD, SESSION_KEY, ControlParams, ControlResult
from .mcp_contract import CORRELATION_KEY, OUTCOME_SCHEMA
from .mcp_server import EFFECTS


def build_server(owner, trace_path):
    trace = Trace(trace_path, configuration="AGENT_MCP")
    known_tools = {item["function"]["name"] for item in owner.tools.schemas()} | {"request_clarification"}

    def record(ctx, kind, *, tool=None, outcome=None, action=None, event_id=None,
               policy_decision="N/A", error_code=None):
        state = owner.execution.state if owner.execution is not None else None
        if event_id is not None and (state is None or state.id != event_id):
            state = owner.store.state(event_id)
        trace.write(state.correlation_id if state and state.correlation_id else uuid4(), kind, method=ctx.method,
            request_id=ctx.request_id, protocol_version=ctx.protocol_version,
            tool=tool if tool is None or tool in known_tools else "<unknown>",
            event_id=state.id if state else None, attempt=state.attempts if state else None, outcome=outcome,
            action=action, policy_decision=policy_decision, error_code=error_code)

    async def list_tools(ctx, params):
        record(ctx, "protocol")
        published = []
        for schema in owner.tools.schemas():
            function = schema["function"]
            name = function["name"]
            published.append(Tool(name=name, description="Effect: " + EFFECTS[name],
                input_schema=function["parameters"], output_schema=OUTCOME_SCHEMA,
                annotations=ToolAnnotations(read_only_hint=not owner.tools.is_mutating(name),
                    destructive_hint=owner.tools.is_mutating(name), open_world_hint=False)))
        return ListToolsResult(tools=published)

    async def call_tool(ctx, params):
        metadata = ctx.meta or {}
        binding = metadata.get(SESSION_KEY)
        record(ctx, "protocol_request", tool=params.name)
        previous_records = len(owner.execution.records) if owner.execution is not None else 0
        if (not owner.valid(binding)
                or metadata.get(CORRELATION_KEY) != binding["correlation_id"]):
            outcome = failure("INVALID_SESSION")
        else:
            outcome = owner.call(params.name, params.arguments or {}, binding)
        if outcome["ok"]:
            status = "DRY_RUN" if owner.dry_run else "PROVISIONAL"
        else:
            status = "DRY_RUN" if outcome["error"]["code"] == "DRY_RUN" else "REJECTED"
        entries = owner.execution.records if owner.execution is not None else []
        decision = entries[previous_records]["policy_decision"] if len(entries) > previous_records else "DENY"
        record(ctx, "protocol_result", tool=params.name, outcome=status, policy_decision=decision,
               error_code=None if outcome["ok"] else outcome["error"]["code"])
        state = owner.execution.state if owner.execution is not None else None
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(outcome, ensure_ascii=False))],
            structured_content=outcome, is_error=not outcome["ok"], meta={"processing_status": status,
                "event_id": state.id if state else None, "attempt": state.attempts if state else None,
                "correlation_id": state.correlation_id if state else None})

    async def control(ctx, params):
        event_id = str(params.event_id) if params.event_id is not None else None
        record(ctx, "control_request", action=params.action, event_id=event_id)
        if params.action == "pending" and params.event_id is None and params.session is None and params.error_code is None:
            outcome = owner.pending()
        elif params.action in ("begin", "state") and params.event_id is not None and params.session is None and params.error_code is None:
            outcome = owner.begin(str(params.event_id)) if params.action == "begin" else owner.state(str(params.event_id))
        elif params.action == "complete" and params.event_id is None and params.error_code is None:
            outcome = owner.complete(params.session)
        elif params.action == "report" and params.event_id is None and params.error_code is None:
            outcome = owner.report(params.session)
        elif params.action == "abort" and params.event_id is None and params.error_code is not None:
            outcome = (owner.abort(PlanningStopped(params.error_code))
                       if owner.valid(params.session) else failure("INVALID_SESSION"))
        else:
            outcome = failure("INVALID_ARGUMENT")
        record(ctx, "control_result", action=params.action, event_id=event_id,
            error_code=None if outcome["ok"] else outcome["error"]["code"],
            outcome=(outcome.get("result", {}).get("status") if isinstance(outcome.get("result"), dict) else None)
            or ("SUCCESS" if outcome["ok"] else "FAILURE"))
        return ControlResult(outcome=outcome)

    server = Server("NotesAndTasks Autonomous", version="0.1.0", on_list_tools=list_tools, on_call_tool=call_tool)
    server.add_request_handler(CONTROL_METHOD, ControlParams, control)
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local autonomous MCP server; explicit enable and event sessions required.")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--timezone", required=True)
    parser.add_argument("--enable", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-attempts", type=int, default=2)
    parser.add_argument("--session-timeout", type=float, default=300)
    parser.add_argument("--trace", type=Path)
    arguments = parser.parse_args(argv)
    try:
        ZoneInfo(arguments.timezone)
        if arguments.max_attempts < 1 or not math.isfinite(arguments.session_timeout) or arguments.session_timeout <= 0:
            raise ValueError("Limits must be positive and finite")
        if not arguments.enable:
            print("Autonomous MCP server disabled.", file=sys.stderr)
            return 0

        async def serve():
            with EventSession(arguments.db, calendar_timezone=arguments.timezone,
                              dry_run=arguments.dry_run, max_attempts=arguments.max_attempts,
                              session_timeout=arguments.session_timeout) as owner:
                server = build_server(owner, arguments.trace or arguments.db.with_suffix(".agent-mcp.chat.jsonl"))
                async def expire():
                    while True:
                        await anyio.sleep(min(0.05, arguments.session_timeout / 4))
                        owner.expire()
                async with anyio.create_task_group() as group:
                    group.start_soon(expire)
                    try:
                        async with stdio_server() as (read, write):
                            await server.run(read, write, server.create_initialization_options())
                    finally:
                        group.cancel_scope.cancel()
        anyio.run(serve)
        return 0
    except (ValueError, ZoneInfoNotFoundError):
        print("Invalid autonomous MCP server configuration.", file=sys.stderr)
        return 2
    except (WorkerBusy, sqlite3.Error, OSError):
        print("Autonomous MCP worker, storage or audit is unavailable.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
