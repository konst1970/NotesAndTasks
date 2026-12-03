"""Non-interactive command adapter for the shared local application services."""

import argparse
from dataclasses import asdict, is_dataclass
from datetime import date
from enum import Enum
import json
from pathlib import Path
from sqlite3 import Error as DatabaseError
import sys
from uuid import UUID

from .audit import AuditError, OperationContext, operation_context
from .common import ValidationError
from .notes import CreateNote, UpdateNote, NotesService, NotFoundError as NoteNotFoundError
from .tasks import CreateTask, UpdateTask, TasksService, Priority, Status, NotFoundError as TaskNotFoundError


class InputError(ValueError):
    """The command cannot be translated into a valid application request."""


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise InputError(message)


def _uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a UUID") from error


def _date(value: str) -> date:
    try:
        result = date.fromisoformat(value)
        if result.isoformat() != value:
            raise ValueError("non-canonical date")
        return result
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be an ISO calendar date (YYYY-MM-DD)") from error


def _enum_type(enum: type[Enum]):
    def parse(value: str):
        try:
            return enum(value)
        except ValueError as error:
            allowed = ", ".join(item.value for item in enum)
            raise argparse.ArgumentTypeError(f"must be one of: {allowed}") from error
    return parse


def _enum_argument(parser: Parser, name: str, enum: type[Enum]) -> None:
    parser.add_argument(name, type=_enum_type(enum), default=argparse.SUPPRESS,
                        metavar="{" + ",".join(item.value for item in enum) + "}")


def _parser() -> Parser:
    parser = Parser(prog="notesandtasks", description="Local notes and tasks; no display or LLM required.")
    parser.add_argument("--db", type=Path, required=True, help="Path to the local SQLite database.")
    parser.add_argument("--timezone", required=True, help="Calendar timezone for task dates, e.g. Europe/Kyiv.")
    parser.add_argument("--json", action="store_true", help="Emit a JSON result or error envelope on stdout.")
    parser.add_argument("--correlation-id", type=_uuid, default=argparse.SUPPRESS,
                        help="Optional UUID linking this operation to a caller trace; otherwise generated.")
    entities = parser.add_subparsers(dest="entity", required=True)
    notes = entities.add_parser("note", help="Maintain notes.")
    actions = notes.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create", help="Create a note.")
    create.add_argument("--title", required=True)
    create.add_argument("--content", default=argparse.SUPPRESS)
    create.add_argument("--tag", dest="tags", action="append", default=argparse.SUPPRESS)
    update = actions.add_parser("update", help="Edit supplied note fields; omit fields to preserve them.")
    update.add_argument("id", type=_uuid)
    update.add_argument("--title", default=argparse.SUPPRESS)
    update.add_argument("--content", default=argparse.SUPPRESS)
    tags = update.add_mutually_exclusive_group()
    tags.add_argument("--tag", dest="tags", action="append", default=argparse.SUPPRESS)
    tags.add_argument("--clear-tags", dest="tags", action="store_const", const=(), default=argparse.SUPPRESS)
    for action in ("get", "delete", "archive", "restore"):
        command = actions.add_parser(action, help=f"{action.capitalize()} an addressed note.")
        command.add_argument("id", type=_uuid)
    listing = actions.add_parser("list", help="List notes in stable creation order.")
    listing.add_argument("--include-archived", action="store_true", default=argparse.SUPPRESS)
    search = actions.add_parser("search", help="Search literal title/content text with optional filters.")
    search.add_argument("text")
    search.add_argument("--tag", default=argparse.SUPPRESS)
    search.add_argument("--include-archived", action="store_true", default=argparse.SUPPRESS)
    for action in ("tag-add", "tag-remove"):
        command = actions.add_parser(action, help=f"{action.replace('-', ' ').capitalize()} using core tag rules.")
        command.add_argument("id", type=_uuid)
        command.add_argument("tag")
    tasks = entities.add_parser("task", help="Maintain tasks.")
    task_actions = tasks.add_subparsers(dest="action", required=True)
    create_task = task_actions.add_parser("create", help="Create a task with core defaults.")
    create_task.add_argument("--title", required=True)
    create_task.add_argument("--description", default=argparse.SUPPRESS)
    _enum_argument(create_task, "--priority", Priority)
    create_task.add_argument("--due-date", type=_date, default=argparse.SUPPRESS)
    create_task.add_argument("--note-id", type=_uuid, default=argparse.SUPPRESS)
    update_task = task_actions.add_parser("update", help="Edit supplied task fields.")
    update_task.add_argument("id", type=_uuid)
    update_task.add_argument("--title", default=argparse.SUPPRESS)
    update_task.add_argument("--description", default=argparse.SUPPRESS)
    _enum_argument(update_task, "--priority", Priority)
    _enum_argument(update_task, "--status", Status)
    due = update_task.add_mutually_exclusive_group()
    due.add_argument("--due-date", type=_date, default=argparse.SUPPRESS)
    due.add_argument("--clear-due-date", dest="due_date", action="store_const", const=None, default=argparse.SUPPRESS)
    for action in ("get", "delete"):
        command = task_actions.add_parser(action, help=f"{action.capitalize()} an addressed task.")
        command.add_argument("id", type=_uuid)
    listing = task_actions.add_parser("list", help="List tasks with intersected filters and inclusive date bounds.")
    _enum_argument(listing, "--status", Status)
    _enum_argument(listing, "--priority", Priority)
    listing.add_argument("--due-from", type=_date, default=argparse.SUPPRESS)
    listing.add_argument("--due-to", type=_date, default=argparse.SUPPRESS)
    search = task_actions.add_parser("search", help="Search literal title/description text.")
    search.add_argument("text")
    for action, enum in (("priority", Priority), ("status", Status)):
        command = task_actions.add_parser(action, help=f"Set task {action}.")
        command.add_argument("id", type=_uuid)
        _enum_argument(command, action, enum)
    deadline = task_actions.add_parser("due-date", help="Set or clear a task deadline.")
    deadline.add_argument("id", type=_uuid)
    due = deadline.add_mutually_exclusive_group(required=True)
    due.add_argument("--date", dest="due_date", type=_date, default=argparse.SUPPRESS)
    due.add_argument("--clear", dest="due_date", action="store_const", const=None, default=argparse.SUPPRESS)
    link = task_actions.add_parser("link", help="Link or relink a task to an existing note.")
    link.add_argument("id", type=_uuid)
    link.add_argument("note_id", type=_uuid)
    unlink = task_actions.add_parser("unlink", help="Remove a task's source-note reference.")
    unlink.add_argument("id", type=_uuid)
    linked = task_actions.add_parser("for-note", help="List tasks linked to an existing note.")
    linked.add_argument("note_id", type=_uuid)
    for action in ("overdue", "summary"):
        command = task_actions.add_parser(action, help=f"Compute task {action} from stored data.")
        command.add_argument("--reference-date", type=_date, default=argparse.SUPPRESS,
                             help="Override the current date in the configured timezone.")
    return parser


def _arguments(namespace: argparse.Namespace, *names: str) -> dict:
    return {name: getattr(namespace, name) for name in names if hasattr(namespace, name)}


def _note_command(namespace: argparse.Namespace, service: NotesService):
    action = namespace.action
    if action == "create":
        return service.create_note(CreateNote(**_arguments(namespace, "title", "content", "tags")))
    if action == "update":
        return service.update_note(namespace.id, UpdateNote(**_arguments(namespace, "title", "content", "tags")))
    if action in ("get", "delete", "archive", "restore"):
        return getattr(service, action + "_note")(namespace.id)
    if action == "list":
        return service.list_notes(**_arguments(namespace, "include_archived"))
    if action == "search":
        return service.search_notes(namespace.text, **_arguments(namespace, "tag", "include_archived"))
    if action == "tag-add":
        return service.add_tag(namespace.id, namespace.tag)
    if action == "tag-remove":
        return service.remove_tag(namespace.id, namespace.tag)
    raise InputError("Choose a supported note action; see note --help.")


def _task_command(namespace: argparse.Namespace, service: TasksService):
    action = namespace.action
    if action == "create":
        return service.create_task(CreateTask(**_arguments(namespace, "title", "description", "priority", "due_date", "note_id")))
    if action == "update":
        return service.update_task(namespace.id, UpdateTask(**_arguments(
            namespace, "title", "description", "priority", "status", "due_date")))
    if action in ("get", "delete"):
        return getattr(service, action + "_task")(namespace.id)
    if action == "list":
        return service.list_tasks(**_arguments(namespace, "status", "priority", "due_from", "due_to"))
    if action == "search":
        return service.search_tasks(namespace.text)
    if action == "priority":
        return service.set_priority(namespace.id, namespace.priority)
    if action == "status":
        return service.set_status(namespace.id, namespace.status)
    if action == "due-date":
        return service.set_due_date(namespace.id, namespace.due_date)
    if action == "link":
        return service.link_task(namespace.id, namespace.note_id)
    if action == "unlink":
        return service.unlink_task(namespace.id)
    if action == "for-note":
        return service.tasks_for_note(namespace.note_id)
    if action == "overdue":
        return service.list_overdue(**_arguments(namespace, "reference_date"))
    if action == "summary":
        return service.task_summary(**_arguments(namespace, "reference_date"))
    raise InputError("Choose a supported task action; see task --help.")


def _json_default(value):
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"Unsupported result type: {type(value).__name__}")


def _human(value) -> str:
    if isinstance(value, dict):
        lines = []
        for key, item in value.items():
            if isinstance(item, dict):
                lines.append(f"{key}:\n" + "\n".join("  " + line for line in _human(item).splitlines()))
            elif isinstance(item, list):
                lines.append(f"{key}: " + ", ".join(map(str, item)))
            else:
                lines.append(f"{key}: {_human(item)}")
        return "\n".join(lines)
    if isinstance(value, list):
        return "\n\n".join(_human(item) for item in value) if value else "No results."
    if value is None:
        return "none"
    if isinstance(value, bool):
        return str(value).lower()
    return str(value)


def _error(json_output: bool, code: str, message: str, exit_status: int) -> int:
    if json_output:
        print(json.dumps({"ok": False, "error": {"code": code, "message": message}}, ensure_ascii=False))
    else:
        print(f"Error [{code}]: {message}", file=sys.stderr)
    return exit_status


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    option_arguments = arguments[:arguments.index("--")] if "--" in arguments else arguments
    json_output = "--json" in option_arguments
    try:
        namespace = _parser().parse_args(arguments)
        with operation_context(OperationContext(configuration="CLI", **_arguments(namespace, "correlation_id"))):
            service = (NotesService(namespace.db) if namespace.entity == "note"
                       else TasksService(namespace.db, calendar_timezone=namespace.timezone))
            try:
                result = (_note_command(namespace, service) if namespace.entity == "note"
                          else _task_command(namespace, service))
            finally:
                service.close()
        if json_output:
            print(json.dumps({"ok": True, "result": result}, default=_json_default, ensure_ascii=False))
        else:
            plain = json.loads(json.dumps(result, default=_json_default, ensure_ascii=False))
            print(_human(plain))
        return 0
    except (InputError, ValidationError) as error:
        return _error(json_output, "INVALID_ARGUMENT", str(error), 2)
    except (NoteNotFoundError, TaskNotFoundError) as error:
        return _error(json_output, "NOT_FOUND", str(error), 3)
    except AuditError as error:
        return _error(json_output, "AUDIT_ERROR", str(error), 1)
    except (DatabaseError, OSError):
        return _error(json_output, "OPERATIONAL_ERROR", "Local storage operation failed.", 1)
