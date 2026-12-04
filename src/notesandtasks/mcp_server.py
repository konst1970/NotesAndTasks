"""Local stdio MCP adapter; the shared services own all application behavior."""

import argparse
import json
from pathlib import Path
import sys
from sqlite3 import Error as DatabaseError
from uuid import UUID, uuid4

import anyio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations

from .audit import OperationContext
from .chatbot import Trace
from .direct_tools import DirectTools
from .mcp_contract import CORRELATION_KEY, OUTCOME_SCHEMA
from .notes import NotesService
from .tasks import TasksService



EFFECTS = {
    "create_note": "Create an active note and a durable note-created event; title is required.",
    "update_note": "Change supplied note fields; omitted fields stay unchanged.",
    "get_note": "Read one note, including an archived note, without changing it.",
    "delete_note": "Permanently delete the note; preserve linked tasks, clear their source and advance their timestamps.",
    "list_notes": "Read active notes; include archived notes only when requested.",
    "search_notes": "Read case-insensitive literal matches in title/content, intersected with an optional tag.",
    "add_tag": "Add a trimmed tag, unique without regard to case.",
    "remove_tag": "Remove a tag without regard to case.",
    "archive_note": "Hide the note from default lists without deleting it.",
    "restore_note": "Return an archived note to active lists.",
    "create_task": "Create a TODO task; omitted priority is MEDIUM and omitted due date/source are absent.",
    "update_task": "Change supplied task fields; omitted fields stay unchanged. DONE records completion time.",
    "get_task": "Read one task without changing it.",
    "delete_task": "Permanently delete the task without deleting its source note.",
    "list_tasks": "Read tasks matching all supplied filters; due-date endpoints are inclusive.",
    "search_tasks": "Read case-insensitive literal matches in task title/description.",
    "set_priority": "Replace task priority with LOW, MEDIUM or HIGH.",
    "set_status": "Replace task status; DONE sets completion time, other statuses clear it.",
    "set_due_date": "Replace the deadline with an ISO date; null clears it.",
    "link_task": "Link to an existing source note, replacing any previous link.",
    "unlink_task": "Clear the source link while preserving task and note.",
    "tasks_for_note": "Read tasks linked to the specified existing note.",
    "list_overdue": "Read unfinished tasks due before the reference date; default is today in the configured timezone.",
    "task_summary": "Read total, status and overdue counts at the reference date; no mutation.",
}


def build_server(notes, tasks, *, trace_path):
    tools = DirectTools(notes, tasks)
    trace = Trace(trace_path, configuration="MCP")

    async def list_tools(ctx, params):
        trace.write(uuid4(), "protocol", method=ctx.method, request_id=ctx.request_id,
                    protocol_version=ctx.protocol_version)
        published = []
        for schema in tools.schemas():
            function = schema["function"]
            name = function["name"]
            mutating = tools.is_mutating(name)
            published.append(Tool(name=name, description="Effect: " + EFFECTS[name],
                input_schema=function["parameters"], output_schema=OUTCOME_SCHEMA,
                annotations=ToolAnnotations(read_only_hint=not mutating,
                    destructive_hint=mutating, open_world_hint=False)))
        return ListToolsResult(tools=published)

    async def call_tool(ctx, params):
        supplied = (ctx.meta or {}).get(CORRELATION_KEY)
        correlation = uuid4()
        if supplied is not None and (not isinstance(supplied, str)):
            outcome = {"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": "Correlation metadata must be a UUID string."}}
        else:
            try:
                correlation = UUID(supplied) if supplied is not None else correlation
            except ValueError:
                outcome = {"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": "Correlation metadata must be a UUID string."}}
            else:
                trace.write(correlation, "protocol_request", method=ctx.method, request_id=ctx.request_id,
                            protocol_version=ctx.protocol_version, tool=params.name)
                outcome = tools.execute(params.name, params.arguments or {},
                    context=OperationContext(configuration="MCP", correlation_id=correlation))
        trace.write(correlation, "protocol_result", method=ctx.method, request_id=ctx.request_id,
                    protocol_version=ctx.protocol_version, tool=params.name,
                    outcome="SUCCESS" if outcome["ok"] else "FAILURE",
                    error_code=None if outcome["ok"] else outcome["error"]["code"])
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(outcome, ensure_ascii=False))],
                              structured_content=outcome, is_error=not outcome["ok"])

    return Server("NotesAndTasks", version="0.1.0", on_list_tools=list_tools, on_call_tool=call_tool)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local NotesAndTasks MCP server; stdio JSON-RPC only.")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--timezone", required=True)
    parser.add_argument("--trace", type=Path, help="Metadata JSONL; defaults to DB basename.mcp.chat.jsonl.")
    arguments = parser.parse_args(argv)

    async def serve():
        notes = tasks = None
        try:
            tasks = TasksService(arguments.db, calendar_timezone=arguments.timezone)
            notes = NotesService(arguments.db)
            server = build_server(notes, tasks, trace_path=arguments.trace or arguments.db.with_suffix(".mcp.chat.jsonl"))
            async with stdio_server() as (read, write):
                await server.run(read, write, server.create_initialization_options())
        finally:
            for service in (notes, tasks):
                if service is not None:
                    service.close()
    try:
        anyio.run(serve)
        return 0
    except ValueError:
        print("Invalid MCP server configuration.", file=sys.stderr)
        return 2
    except (DatabaseError, OSError):
        print("MCP server storage or trace is unavailable.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
