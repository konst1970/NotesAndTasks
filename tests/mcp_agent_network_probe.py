"""Test-only Python socket guard around the actual A5/A6 CLI and MCP server."""

import ipaddress
import json
import os
from pathlib import Path
import socket
import sys


mode, logfile, *arguments = sys.argv[1:]
phase = "probe"


def record(kind, **fields):
    with Path(logfile).open("a") as output:
        output.write(json.dumps(dict(pid=os.getpid(), role=mode, phase=phase, kind=kind, **fields)) + "\n")


def local(host):
    if isinstance(host, bytes):
        host = host.decode("ascii")
    if isinstance(host, str) and host.casefold() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


original_connect, original_connect_ex, original_lookup = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo


def check(sock, address):
    if sock.family in (socket.AF_INET, socket.AF_INET6):
        allowed = local(address[0])
        record("connect", host=address[0], port=address[1], allowed=allowed)
        if not allowed:
            raise OSError("Test guard blocked external network access before connecting")


def connect(sock, address):
    check(sock, address)
    return original_connect(sock, address)


def connect_ex(sock, address):
    check(sock, address)
    return original_connect_ex(sock, address)


def lookup(host, *args, **kwargs):
    allowed = local(host)
    record("dns", host=host, allowed=allowed)
    if not allowed:
        raise OSError("Test guard blocked external name resolution")
    return original_lookup(host, *args, **kwargs)


socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = connect, connect_ex, lookup
record("installed")
with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
    try:
        probe.connect(("192.0.2.1", 9))
    except OSError:
        pass
    else:
        raise AssertionError("External-connect guard was not active")
phase = "application"

if mode == "server":
    from notesandtasks.mcp_agent_server import main
elif mode == "A6":
    from notesandtasks.mcp_agent_tools import AgentMCPTools
    original_init = AgentMCPTools.__init__
    def guarded_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self.parameters = self.parameters.model_copy(update={"args": ["-m", "tests.mcp_agent_network_probe",
            "server", logfile, *self.parameters.args[2:]]})
    AgentMCPTools.__init__ = guarded_init
    from notesandtasks.mcp_agent import main
else:
    assert mode == "A5"
    from notesandtasks.agent import main
raise SystemExit(main(arguments))
