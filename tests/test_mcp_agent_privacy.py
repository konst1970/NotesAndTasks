"""Actual A5/A6 reference provider paths with external Python socket access blocked."""

import json
import os
import subprocess
import sys

import pytest
pytest.importorskip("mcp")

from tests.test_agent_terminal import seed
from tests.test_agent_workflows import extraction
from tests.test_chatbot import assistant
from tests.test_chatbot_terminal import server
from tests.test_tasks import snapshot


def invoke(adapter, database, logfile, *options):
    environment = dict(os.environ)
    for key in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy"):
        environment[key] = "http://192.0.2.1:9"
    environment["NO_PROXY"] = environment["no_proxy"] = ""
    return subprocess.run([sys.executable, "-m", "tests.mcp_agent_network_probe", adapter, str(logfile),
        "--db", str(database), "--timezone", "Europe/Kyiv", *options], input="", capture_output=True,
        text=True, timeout=25, env=environment)


def network_records(path):
    records = [json.loads(line) for line in path.read_text().splitlines()]
    roles = {row["role"] for row in records}
    for role in roles:
        assert any(row["kind"] == "installed" and row["role"] == role for row in records)
        assert any(row["phase"] == "probe" and row["role"] == role and row.get("allowed") is False for row in records)
    application = [row for row in records if row["phase"] == "application"]
    assert all(row.get("allowed") is True for row in application)
    assert all(secret not in path.read_text() for secret in ("Article preparation", "Submit the article", "PrivateContentSentinel"))
    return roles, application


@pytest.mark.parametrize("adapter", ["A5", "A6"])
def test_reference_execution_uses_only_loopback_provider_with_external_egress_blocked(server, tmp_path, adapter):
    """TC-Q04: actual provider HTTP and A6 stdio; guard covers both application processes."""
    url, state = server
    database, network = tmp_path / "synthetic.sqlite3", tmp_path / "network.jsonl"
    note = seed(database)
    state["responses"] = [extraction(note.id), assistant()]
    result = invoke(adapter, database, network, "--enable", "--model", "synthetic:3b", "--base-url", url, "--json")
    assert result.returncode == 0 and result.stderr == "", result.stderr
    assert json.loads(result.stdout)["events"][0]["status"] == "COMPLETED"
    assert len(snapshot(database)["tasks"]) == 3 and len(state["requests"]) == 2
    roles, records = network_records(network)
    assert roles == ({"A5"} if adapter == "A5" else {"A6", "server"})
    assert any(row["kind"] == "connect" and row["host"] == "127.0.0.1" for row in records)
    assert not any(row["role"] == "server" and row["kind"] == "connect" for row in records)


@pytest.mark.parametrize("adapter", ["A5", "A6"])
@pytest.mark.parametrize("options", [["--base-url", "https://example.com", "--model", "synthetic:3b"],
    ["--model", "synthetic:cloud"]])
def test_external_endpoint_and_cloud_alias_are_rejected_before_any_application_connection(tmp_path, adapter, options):
    database, network = tmp_path / "absent.sqlite3", tmp_path / "network.jsonl"
    result = invoke(adapter, database, network, "--enable", *options)
    assert result.returncode == 2 and "Traceback" not in result.stderr and not database.exists()
    _, application = network_records(network)
    assert application == []


@pytest.mark.parametrize("adapter", ["A5", "A6"])
@pytest.mark.parametrize("fault", ["remote_inventory", "redirect"])
def test_unverified_model_or_redirect_never_bypasses_local_provider_policy(server, tmp_path, adapter, fault):
    url, state = server
    database, network = tmp_path / "synthetic.sqlite3", tmp_path / "network.jsonl"
    note = seed(database)
    state["responses"] = [extraction(note.id)]
    state["remote"] = fault == "remote_inventory"
    state["redirect"] = fault == "redirect"
    result = invoke(adapter, database, network, "--enable", "--model", "synthetic:3b", "--base-url", url, "--json")
    assert result.returncode == 1 and "Traceback" not in result.stderr
    event = json.loads(result.stdout)["events"][0]
    assert event["status"] == "RETRY_PENDING" and event["error"]["code"] == "PROVIDER_ERROR"
    assert snapshot(database)["tasks"] == [] and state["trap"] == 0
    assert len(state["requests"]) == (0 if fault == "remote_inventory" else 1)
    network_records(network)
