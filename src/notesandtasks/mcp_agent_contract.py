"""Trusted autonomous MCP controls, separate from model-visible domain tools."""

from typing import Literal
from uuid import UUID

from mcp import types
from pydantic import ConfigDict, Field
from jsonschema import Draft202012Validator, FormatChecker

from .mcp_contract import OUTCOME_SCHEMA


CONTROL_METHOD = "notesandtasks/agent"
SESSION_KEY = "notesandtasks/event_session"


class ControlParams(types.RequestParams):
    model_config = ConfigDict(extra="forbid")
    meta: dict | None = Field(default=None, alias="_meta")
    action: Literal["pending", "state", "begin", "complete", "abort", "report"]
    event_id: UUID | None = None
    session: dict | None = None
    error_code: Literal["PROVIDER_ERROR", "MODEL_ERROR", "STEP_LIMIT", "OPERATIONAL_ERROR", "AUDIT_ERROR"] | None = None


class ControlResult(types.Result):
    outcome: dict


IDENTIFIER = {"type": "string", "format": "uuid"}
ATTEMPTS = {"type": "integer", "minimum": 0}


def _object(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


STATE_SCHEMA = _object({
    "id": IDENTIFIER, "note_id": IDENTIFIER,
    "status": {"enum": ["PENDING", "RUNNING", "COMPLETED", "FAILED", "SKIPPED"]},
    "attempts": ATTEMPTS,
    "correlation_id": {"type": ["string", "null"], "format": "uuid"},
    "error_code": {"type": ["string", "null"]},
})
SESSION_SCHEMA = _object({"event_id": IDENTIFIER, "attempt": ATTEMPTS,
                          "correlation_id": IDENTIFIER, "token": IDENTIFIER})
REPORT_SCHEMA = _object({
    "event_id": IDENTIFIER, "correlation_id": IDENTIFIER, "attempts": ATTEMPTS,
    "status": {"enum": ["COMPLETED", "DRY_RUN", "FAILED", "SKIPPED", "RETRY_PENDING"]},
    "message": {"type": "string"},
    "results": {"type": "array", "items": _object({"tool": {"type": "string"}, "outcome": OUTCOME_SCHEMA})},
    "error": {"oneOf": [{"type": "null"}, _object({"code": {"type": "string"}, "message": {"type": "string"}})]},
    "proposal": {"type": "array", "items": _object({"name": {"type": "string"}, "arguments": {"type": "object"}})},
})


def _validate(schema, value):
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(value)


def validate_control_result(params, outcome, *, dry_run):
    """Reject malformed or foreign control acknowledgements before trusting them."""
    _validate(OUTCOME_SCHEMA, outcome)
    if not outcome["ok"]:
        return
    value = outcome["result"]
    if params.action == "pending":
        _validate({"type": "array", "items": STATE_SCHEMA}, value)
    elif params.action == "state":
        _validate(STATE_SCHEMA, value)
        if value["id"] != str(params.event_id):
            raise ValueError("Foreign event state")
    elif params.action == "begin":
        if isinstance(value, dict) and value.get("session") is not None:
            _validate(_object({"status": {"enum": ["RUNNING", "DRY_RUN"]}, "session": SESSION_SCHEMA,
                "note_id": IDENTIFIER, "dry_run": {"type": "boolean"}}), value)
            if (value["session"]["event_id"] != str(params.event_id) or value["dry_run"] != dry_run
                    or value["status"] != ("DRY_RUN" if dry_run else "RUNNING")
                    or (not dry_run and value["session"]["attempt"] < 1)):
                raise ValueError("Inconsistent event session")
        else:
            _validate(_object({"status": {"enum": ["COMPLETED", "FAILED", "SKIPPED"]},
                "session": {"type": "null"}, "event": STATE_SCHEMA}), value)
            if value["event"]["id"] != str(params.event_id) or value["event"]["status"] != value["status"]:
                raise ValueError("Foreign terminal event")
    else:
        _validate(REPORT_SCHEMA, value)
        binding = params.session or {}
        if (value["event_id"] != binding.get("event_id") or value["attempts"] != binding.get("attempt")
                or value["correlation_id"] != binding.get("correlation_id")):
            raise ValueError("Foreign event report")
        success = value["status"] in ("COMPLETED", "DRY_RUN")
        if success != (value["error"] is None):
            raise ValueError("Inconsistent event report")
        if value["status"] == "COMPLETED" and (dry_run or any(not item["outcome"]["ok"] for item in value["results"])):
            raise ValueError("Unconfirmed completed effects")
        if value["status"] == "DRY_RUN" and not dry_run:
            raise ValueError("Unexpected preview report")
