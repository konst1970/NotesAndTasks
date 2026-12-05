"""Autonomous control metadata is typed independently of domain tool arguments."""

import subprocess
import sys


def test_control_contract_loads_with_warnings_as_errors_and_rejects_extra_fields():
    source = """
from pydantic import ValidationError
from notesandtasks.mcp_agent_contract import ControlParams
assert ControlParams(action='pending', _meta={'caller': 'trusted'}).meta == {'caller': 'trusted'}
try:
    ControlParams(action='pending', policy_decision='ALLOW')
except ValidationError:
    pass
else:
    raise AssertionError('Undeclared control fields must be rejected')
"""
    process = subprocess.run([sys.executable, "-Werror", "-c", source], text=True,
                             capture_output=True, timeout=15)
    assert process.returncode == 0, process.stderr
