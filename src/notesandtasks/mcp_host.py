"""Human-initiated MCP AI host using the shared provider and review controller."""

import argparse
from pathlib import Path
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mcp.client.stdio import StdioServerParameters

from .chatbot import Chatbot, run_terminal
from .mcp_tools import MCPConnectionError, MCPTools
from .providers import OllamaProvider, Provider


class MCPHost(Chatbot):
    """The conversation controller operates on discovered MCP tools, not services."""

    def __init__(self, provider: Provider, tools: MCPTools, *, trace_path, max_steps=8):
        super().__init__(provider, tools, trace_path=trace_path, max_steps=max_steps, configuration="MCP")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local MCP AI host with reviewed tools and a replaceable Ollama provider.")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--timezone", required=True)
    parser.add_argument("--model", required=True, help="Exact installed local Ollama model name.")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434", help="Loopback Ollama origin.")
    parser.add_argument("--timeout", type=float, default=60, help="Provider timeout in seconds.")
    parser.add_argument("--mcp-timeout", type=float, default=10, help="Local protocol timeout in seconds.")
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--trace", type=Path, help="Host metadata JSONL; defaults to DB basename.mcp-host.chat.jsonl.")
    parser.add_argument("--protocol-trace", type=Path, help="Server metadata JSONL; defaults to DB basename.mcp.chat.jsonl.")
    parser.add_argument("--json", action="store_true", help="One JSON reply per request; no input prompts.")
    arguments = parser.parse_args(argv)
    try:
        ZoneInfo(arguments.timezone)
        if arguments.max_steps < 1:
            raise ValueError("max_steps must be a positive integer")
        provider = OllamaProvider(arguments.model, base_url=arguments.base_url, timeout=arguments.timeout)
        parameters = StdioServerParameters(command=sys.executable, args=["-m", "notesandtasks.mcp_server",
            "--db", str(arguments.db), "--timezone", arguments.timezone,
            "--trace", str(arguments.protocol_trace or arguments.db.with_suffix(".mcp.chat.jsonl"))])
        with MCPTools(parameters, timeout=arguments.mcp_timeout) as tools:
            host = MCPHost(provider, tools, trace_path=arguments.trace or arguments.db.with_suffix(".mcp-host.chat.jsonl"),
                           max_steps=arguments.max_steps)
            return run_terminal(host, arguments.json)
    except (ValueError, ZoneInfoNotFoundError):
        print("Invalid MCP host configuration.", file=sys.stderr)
        return 2
    except (MCPConnectionError, OSError):
        print("MCP host storage, trace or protocol session is unavailable.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
