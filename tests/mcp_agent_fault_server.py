"""Real autonomous server with faults injected after the actual effect/commit."""

from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

import anyio
from mcp import types

from notesandtasks import mcp_agent_server
from notesandtasks.mcp_agent_contract import CONTROL_METHOD, ControlParams


mode, marker, *arguments = sys.argv[1:]
marker = Path(marker)
original_build = mcp_agent_server.build_server


def mark(phase):
    with marker.open("a") as stream:
        stream.write(json.dumps({"pid": os.getpid(), "phase": phase}) + "\n")


def build(owner, trace):
    mark("started")
    server = original_build(owner, trace)
    domain_handler = server.get_request_handler("tools/call").handler
    control_handler = server.get_request_handler(CONTROL_METHOD).handler

    async def domain(ctx, params):
        result = await domain_handler(ctx, params)
        if params.name == "create_task" and result.structured_content["ok"]:
            mark("task_provisional")
            if mode == "domain_disconnect":
                os._exit(87)
            if mode == "domain_timeout":
                await anyio.sleep(60)
            if mode == "domain_malformed":
                return result.model_copy(update={"structured_content": {"ok": True}})
            if mode == "domain_inconsistent":
                return result.model_copy(update={"is_error": True})
            if mode == "domain_foreign":
                return result.model_copy(update={"meta": {"processing_status": "PROVISIONAL",
                    "event_id": str(uuid4()), "attempt": 1, "correlation_id": str(uuid4())}})
        return result

    async def control(ctx, params):
        result = await control_handler(ctx, params)
        if result.outcome["ok"] and params.action in ("begin", "complete", "abort", "report"):
            mark("control_" + params.action)
            if mode == params.action + "_disconnect":
                os._exit(88 if params.action == "complete" else 86)
            if mode == params.action + "_timeout":
                await anyio.sleep(60)
            if mode == params.action + "_malformed":
                return result.model_copy(update={"outcome": {"ok": True, "result": {}}})
            if mode == params.action + "_foreign":
                outcome = deepcopy(result.outcome)
                if params.action == "begin":
                    outcome["result"]["session"]["event_id"] = str(uuid4())
                else:
                    outcome["result"]["event_id"] = str(uuid4())
                return result.model_copy(update={"outcome": outcome})
        return result

    server.add_request_handler("tools/call", types.CallToolRequestParams, domain)
    server.add_request_handler(CONTROL_METHOD, ControlParams, control)
    return server


mcp_agent_server.build_server = build
raise SystemExit(mcp_agent_server.main(arguments))
