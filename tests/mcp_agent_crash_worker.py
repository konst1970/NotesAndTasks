"""Headless client held after real provisional writes for parent-owned SIGKILL."""

import json
import os
from pathlib import Path
import sys
import time

from tests.test_mcp_agent_reconciliation import fault_tools


database, trace, marker, maximum = sys.argv[1:]
with fault_tools(Path(database), Path(trace), Path(marker), "plain", max_attempts=int(maximum)) as remote:
    event = remote.control("pending")["result"][0]
    assert remote.control("begin", event_id=event["id"])["ok"]
    assert remote.execute("get_note", {"note_id": event["note_id"]})["ok"]
    assert remote.execute("create_task", {"title": "Submit the article", "note_id": event["note_id"]})["ok"]
    server = json.loads(Path(marker).read_text().splitlines()[0])["pid"]
    print(json.dumps({"phase": "provisional", "client_pid": os.getpid(), "server_pid": server,
                      "event_id": event["id"]}), flush=True)
    time.sleep(60)
raise AssertionError("Parent did not terminate the synthetic worker")
