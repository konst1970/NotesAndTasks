"""Shared MCP wire envelope; no application service or SDK dependency."""

CORRELATION_KEY = "notesandtasks/correlation_id"

OUTCOME_SCHEMA = {"type": "object", "oneOf": [
    {"properties": {"ok": {"const": True}, "result": {}},
     "required": ["ok", "result"], "additionalProperties": False},
    {"properties": {"ok": {"const": False}, "error": {
        "type": "object", "properties": {"code": {"type": "string"}, "message": {"type": "string"}},
        "required": ["code", "message"], "additionalProperties": False}},
     "required": ["ok", "error"], "additionalProperties": False}]}

