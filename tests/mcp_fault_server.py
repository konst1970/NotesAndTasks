"""Synthetic MCP peer that commits once then loses or corrupts its reply."""

import json
import os
import sys

import anyio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations

from notesandtasks.direct_tools import DirectTools
from notesandtasks.notes import NotesService
from notesandtasks.tasks import TasksService


async def main():
    mode, database = sys.argv[1:]
    notes = NotesService(database)
    tasks = TasksService(database, calendar_timezone="Europe/Kyiv")
    tools = DirectTools(notes, tasks)

    async def listed(ctx, params):
        schema = next(schema["function"] for schema in tools.schemas() if schema["function"]["name"] == "create_note")
        return ListToolsResult(tools=[Tool(name="create_note", input_schema=schema["parameters"],
            annotations=ToolAnnotations(read_only_hint=False, open_world_hint=False))])

    async def called(ctx, params):
        outcome = tools.execute(params.name, params.arguments)
        if mode == "disconnect":
            os._exit(0)
        if mode == "timeout":
            await anyio.sleep(30)
        if mode == "malformed":
            outcome = {"ok": True}
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(outcome))],
            structured_content=outcome, is_error=mode == "inconsistent")

    server = Server("SyntheticFaultPeer", on_list_tools=listed, on_call_tool=called)
    try:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())
    finally:
        notes.close()
        tasks.close()


if __name__ == "__main__":
    anyio.run(main)
