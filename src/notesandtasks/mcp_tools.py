"""Synchronous conversation boundary using a local stdio MCP subprocess."""

from copy import deepcopy
from functools import partial
import math
from uuid import uuid4

import anyio
from anyio.from_thread import start_blocking_portal
from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from .direct_tools import ToolInputError
from .mcp_contract import CORRELATION_KEY, OUTCOME_SCHEMA


class MCPConnectionError(RuntimeError):
    """The local MCP session could not be initialized."""


class MCPTools:
    """Discovered wire contracts; all domain operations execute in the server."""

    def __init__(self, parameters: StdioServerParameters, *, timeout=10):
        if not isinstance(parameters, StdioServerParameters):
            raise ValueError("MCP requires local stdio server parameters")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("MCP timeout must be positive and finite")
        self.parameters, self.timeout = parameters, timeout
        self._alive = False
        self._entered = False
        self._tools = {}

    async def _connection(self, *, task_status=anyio.TASK_STATUS_IGNORED):
        try:
            async with Client(self.parameters, mode="legacy", read_timeout_seconds=self.timeout, cache=None) as client:
                self._client = client
                self.server_info, self.protocol_version = client.server_info, client.protocol_version
                with anyio.fail_after(self.timeout):
                    listed = await client.list_tools()
                for tool in listed.tools:
                    Draft202012Validator.check_schema(tool.input_schema)
                    if tool.name in self._tools:
                        raise ValueError("Duplicate MCP tool")
                    self._tools[tool.name] = tool
                self._stop = anyio.Event()
                self._alive = True
                task_status.started()
                await self._stop.wait()
        finally:
            self._alive = False

    def __enter__(self):
        if self._entered:
            raise MCPConnectionError("MCP session cannot be reused")
        self._entered = True
        self._manager = start_blocking_portal()
        self._portal = self._manager.__enter__()
        try:
            self._future, _ = self._portal.start_task(self._connection)
        except Exception:
            self._manager.__exit__(None, None, None)
            raise MCPConnectionError("Local MCP server initialization failed.") from None
        return self

    def __exit__(self, *exc):
        try:
            if not self._future.done():
                self._portal.call(self._stop.set)
            self._future.result()
        finally:
            self._alive = False
            self._manager.__exit__(None, None, None)

    def schemas(self):
        return [{"type": "function", "function": {"name": tool.name,
            "description": tool.description, "parameters": deepcopy(tool.input_schema)}}
            for tool in self._tools.values()]

    def is_mutating(self, name):
        if not isinstance(name, str) or name not in self._tools:
            raise ToolInputError("Unknown tool")
        annotations = self._tools[name].annotations
        return not (annotations and annotations.read_only_hint is True)

    def prepare(self, name, arguments):
        if not isinstance(name, str) or name not in self._tools:
            raise ToolInputError("Unknown tool")
        try:
            Draft202012Validator(self._tools[name].input_schema, format_checker=FormatChecker()).validate(arguments)
        except ValidationError:
            raise ToolInputError("Arguments do not match the declared MCP schema") from None
        return deepcopy(arguments)

    async def _call(self, name, arguments, correlation):
        with anyio.fail_after(self.timeout):
            # The session API sends once; no schema refresh or input-required retry loop.
            result = await self._client.session.call_tool(name, arguments,
                meta={CORRELATION_KEY: str(correlation)})
        outcome = result.structured_content
        Draft202012Validator(OUTCOME_SCHEMA).validate(outcome)
        if result.is_error != (not outcome["ok"]):
            raise ValueError("Inconsistent MCP outcome")
        return deepcopy(outcome)

    def execute(self, name, arguments, *, context=None):
        try:
            values = self.prepare(name, arguments)
        except ToolInputError as error:
            return {"ok": False, "error": {"code": "UNKNOWN_TOOL" if str(error) == "Unknown tool" else "INVALID_ARGUMENT",
                                           "message": str(error)}}
        if not self._alive:
            return {"ok": False, "error": {"code": "MCP_UNAVAILABLE", "message": "MCP session is unavailable; no call was sent."}}
        try:
            return self._portal.call(partial(self._call, name, values,
                context.correlation_id if context else uuid4()))
        except Exception:
            self._alive = False
            return {"ok": False, "error": {"code": "OUTCOME_UNKNOWN",
                "message": "MCP response unavailable or invalid; outcome unknown. Inspect persistent state before retrying; no call was replayed."}}
