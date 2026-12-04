"""Typed JSON tools that call only the shared application services."""

from copy import deepcopy
from dataclasses import MISSING, asdict, dataclass, fields, is_dataclass
from datetime import date
from enum import Enum
from sqlite3 import Error as DatabaseError
from typing import Callable
from uuid import UUID

from .audit import AuditError, OperationContext, operation_context
from .common import Unset, ValidationError
from .notes import CreateNote, UpdateNote, NotFoundError as NoteNotFound
from .tasks import CreateTask, UpdateTask, Priority, Status, NotFoundError as TaskNotFound


class ToolInputError(ValueError):
    """A tool name or JSON argument cannot be translated to a typed request."""


def plain(value):
    """Convert typed service outcomes to JSON values without changing their meaning."""
    if is_dataclass(value):
        return plain(asdict(value))
    if isinstance(value, dict):
        return {str(key.value if isinstance(key, Enum) else key): plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


@dataclass(frozen=True)
class Tool:
    name: str
    handler: Callable
    properties: dict
    required: tuple[str, ...]
    mutating: bool
    command: type | None = None
    identifier: str | None = None

    def schema(self):
        properties = {name: deepcopy(schema) for name, schema in self.properties.items()}
        if self.command:
            for field in fields(self.command):
                if field.name not in self.required and field.default is not MISSING and not isinstance(field.default, Unset):
                    properties[field.name]["default"] = plain(field.default)
        return {"type": "function", "function": {"name": self.name,
            "description": self.handler.__doc__ or self.name.replace("_", " "),
            "parameters": {"type": "object", "properties": properties,
                           "required": list(self.required), "additionalProperties": False}}}


STRING = {"type": "string"}
IDENTIFIER = {"type": "string", "format": "uuid"}
TAGS = {"type": "array", "items": STRING}
BOOLEAN = {"type": "boolean"}
DATE = {"type": ["string", "null"], "format": "date"}
SOURCE = {"type": ["string", "null"], "format": "uuid"}
PRIORITY = {"type": "string", "enum": [item.value for item in Priority]}
STATUS = {"type": "string", "enum": [item.value for item in Status]}


def _parse(value, schema, name):
    kind = schema["type"]
    if value is None and isinstance(kind, list) and "null" in kind:
        return None
    if isinstance(kind, list):
        kind = next(item for item in kind if item != "null")
    if kind == "string" and not isinstance(value, str):
        raise ToolInputError(f"{name} must be a string")
    if kind == "boolean" and type(value) is not bool:
        raise ToolInputError(f"{name} must be a boolean")
    if kind == "array":
        if not isinstance(value, list):
            raise ToolInputError(f"{name} must be an array")
        return [_parse(item, schema["items"], name) for item in value]
    if "enum" in schema and value not in schema["enum"]:
        raise ToolInputError(f"{name} must be one of: {', '.join(schema['enum'])}")
    if "enum" in schema:
        return {"priority": Priority, "status": Status}[name](value)
    try:
        if schema.get("format") == "uuid":
            return UUID(value)
        if schema.get("format") == "date":
            result = date.fromisoformat(value)
            if result.isoformat() != value:
                raise ValueError()
            return result
    except ValueError as error:
        raise ToolInputError(f"{name} must be a valid {schema['format']}") from error
    return value


class DirectTools:
    """Explicit tool allowlist; trusted callers supply audit configuration separately."""

    def __init__(self, notes, tasks):
        self._tools = {}
        fields = {"title": STRING, "content": STRING, "tags": TAGS}
        self._add(notes.create_note, fields, ("title",), True, CreateNote)
        self._add(notes.update_note, {"note_id": IDENTIFIER, **fields}, ("note_id",), True, UpdateNote, "note_id")
        for name in ("get_note", "delete_note", "archive_note", "restore_note"):
            self._add(getattr(notes, name), {"note_id": IDENTIFIER}, ("note_id",), name != "get_note")
        self._add(notes.list_notes, {"include_archived": BOOLEAN})
        self._add(notes.search_notes, {"text": STRING, "tag": {"type": ["string", "null"]},
                                      "include_archived": BOOLEAN}, ("text",))
        for name in ("add_tag", "remove_tag"):
            self._add(getattr(notes, name), {"note_id": IDENTIFIER, "tag": STRING}, ("note_id", "tag"), True)
        fields = {"title": STRING, "description": STRING, "priority": PRIORITY, "due_date": DATE}
        self._add(tasks.create_task, {**fields, "note_id": SOURCE}, ("title",), True, CreateTask)
        self._add(tasks.update_task, {"task_id": IDENTIFIER, **fields, "status": STATUS},
                  ("task_id",), True, UpdateTask, "task_id")
        for name in ("get_task", "delete_task", "unlink_task"):
            self._add(getattr(tasks, name), {"task_id": IDENTIFIER}, ("task_id",), name != "get_task")
        for name, field, schema in (("set_priority", "priority", PRIORITY), ("set_status", "status", STATUS),
                                    ("set_due_date", "due_date", DATE), ("link_task", "note_id", IDENTIFIER)):
            self._add(getattr(tasks, name), {"task_id": IDENTIFIER, field: schema}, ("task_id", field), True)
        self._add(tasks.list_tasks, {"status": STATUS, "priority": PRIORITY, "due_from": DATE, "due_to": DATE})
        self._add(tasks.search_tasks, {"query": STRING}, ("query",))
        self._add(tasks.tasks_for_note, {"note_id": IDENTIFIER}, ("note_id",))
        for name in ("list_overdue", "task_summary"):
            self._add(getattr(tasks, name), {"reference_date": DATE})

    def _add(self, handler, properties, required=(), mutating=False, command=None, identifier=None):
        self._tools[handler.__name__] = Tool(handler.__name__, handler, properties, required, mutating, command, identifier)

    def schemas(self):
        return [tool.schema() for tool in self._tools.values()]

    def is_mutating(self, name):
        if name not in self._tools:
            raise ToolInputError("Unknown tool")
        return self._tools[name].mutating

    def prepare(self, name, arguments):
        if not isinstance(name, str) or name not in self._tools:
            raise ToolInputError("Unknown tool")
        tool = self._tools[name]
        if not isinstance(arguments, dict) or set(arguments) - set(tool.properties):
            raise ToolInputError("Arguments must be an object containing only declared fields")
        if set(tool.required) - set(arguments):
            raise ToolInputError("Missing required arguments: " + ", ".join(sorted(set(tool.required) - set(arguments))))
        return {key: _parse(value, tool.properties[key], key) for key, value in arguments.items()}

    def execute(self, name: str, arguments: dict, *, context: OperationContext | None = None) -> dict:
        try:
            values = self.prepare(name, arguments)
            tool = self._tools[name]
            with operation_context(context or OperationContext(configuration="CHAT")):
                if tool.command:
                    identifier = values.pop(tool.identifier) if tool.identifier else None
                    command = tool.command(**values)
                    outcome = tool.handler(identifier, command) if tool.identifier else tool.handler(command)
                else:
                    outcome = tool.handler(**values)
            return {"ok": True, "result": plain(outcome)}
        except ToolInputError as error:
            return {"ok": False, "error": {"code": "UNKNOWN_TOOL" if str(error) == "Unknown tool" else "INVALID_ARGUMENT", "message": str(error)}}
        except ValidationError as error:
            return {"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": str(error)}}
        except (NoteNotFound, TaskNotFound) as error:
            return {"ok": False, "error": {"code": "NOT_FOUND", "message": str(error)}}
        except AuditError:
            return {"ok": False, "error": {"code": "AUDIT_ERROR", "message": "Audit storage is unavailable; operation rolled back."}}
        except (DatabaseError, OSError):
            return {"ok": False, "error": {"code": "OPERATIONAL_ERROR", "message": "Local storage operation failed."}}
