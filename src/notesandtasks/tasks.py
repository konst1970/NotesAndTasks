"""Shared task operations backed by the same local SQLite database as notes."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import Enum
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .common import (
    SQLiteService, Unset, ValidationError, contains_literal, identifier, text, title, utc_now,
)
from .notes import NotFoundError as NoteNotFoundError
from .audit import audited


class Priority(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class Status(str, Enum):
    TODO = "TODO"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class CreateTask:
    title: str | None = None
    description: str = ""
    priority: Priority = Priority.MEDIUM
    due_date: date | None = None
    note_id: UUID | None = None


@dataclass(frozen=True)
class UpdateTask:
    """Only supplied fields change; null does not clear required text fields."""

    title: str | Unset = Unset.VALUE
    description: str | Unset = Unset.VALUE
    priority: Priority | Unset = Unset.VALUE
    due_date: date | None | Unset = Unset.VALUE
    status: Status | Unset = Unset.VALUE


@dataclass(frozen=True)
class Task:
    id: UUID
    note_id: UUID | None
    title: str
    description: str
    priority: Priority
    status: Status
    due_date: date | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


@dataclass(frozen=True)
class DeletedTask:
    id: UUID


@dataclass(frozen=True)
class TaskSummary:
    by_status: dict[Status, int]
    by_priority: dict[Priority, int]
    overdue: int


class NotFoundError(LookupError):
    """An addressed task does not exist; domain data remains unchanged."""

    def __init__(self, task_id: UUID):
        self.task_id = task_id
        super().__init__(f"task not found: {task_id}")


def _priority(value: Priority) -> Priority:
    if not isinstance(value, Priority):
        raise ValidationError("priority must be a Priority enum")
    return value


def _date(value: date | None, field: str) -> date | None:
    if value is not None and type(value) is not date:
        raise ValidationError(f"{field} must be a calendar date or null")
    return value


def _status(value: Status) -> Status:
    if not isinstance(value, Status):
        raise ValidationError("status must be a Status enum")
    return value


def _overdue(task: Task, reference: date) -> bool:
    return (task.due_date is not None and task.due_date < reference
            and task.status in (Status.TODO, Status.IN_PROGRESS))


class TasksService(SQLiteService):
    """Typed local task boundary with an explicitly configured calendar timezone.

    Commands accept UUID objects, date-only values and the declared enums.
    Adapters parse external input before calling this shared boundary.
    """

    def __init__(
        self, database: str | Path, *, calendar_timezone: str,
        clock: Callable[[], datetime] = utc_now,
        audit_clock: Callable[[], datetime] = utc_now,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        if not isinstance(calendar_timezone, str):
            raise ValidationError("calendar_timezone must be a timezone name")
        try:
            self._timezone = ZoneInfo(calendar_timezone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValidationError("calendar_timezone must name an available timezone") from error
        super().__init__(database, clock=clock, audit_clock=audit_clock, connection=connection)

    @audited
    def create_task(self, command: CreateTask) -> Task:
        if not isinstance(command, CreateTask):
            raise ValidationError("command must be a CreateTask")
        validated_title = title(command.title)
        description = text(command.description, "description")
        priority = _priority(command.priority)
        due = _date(command.due_date, "due_date")
        if command.note_id is not None:
            self._require_note(command.note_id)
        now = self._now()
        task = Task(uuid4(), command.note_id, validated_title, description,
                    priority, Status.TODO, due, now, now)
        self._connection.execute(
            "INSERT INTO tasks "
            "(id, note_id, title, description, priority, status, due_date, "
            "created_at, updated_at, completed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(task.id), str(task.note_id) if task.note_id is not None else None,
             task.title, task.description, task.priority.value,
             task.status.value, due.isoformat() if due is not None else None,
             now.isoformat(), now.isoformat(), None),
        )
        return task

    @audited
    def get_task(self, task_id: UUID) -> Task:
        identifier(task_id, "task_id")
        row = self._connection.execute(
            "SELECT * FROM tasks WHERE id = ?", (str(task_id),),
        ).fetchone()
        if row is None:
            raise NotFoundError(task_id)
        return self._decode(row)

    @audited
    def update_task(self, task_id: UUID, command: UpdateTask) -> Task:
        if not isinstance(command, UpdateTask):
            raise ValidationError("command must be an UpdateTask")
        old = self.get_task(task_id)
        changed_title = old.title if command.title is Unset.VALUE else title(command.title)
        description = (old.description if command.description is Unset.VALUE
                       else text(command.description, "description"))
        priority = old.priority if command.priority is Unset.VALUE else _priority(command.priority)
        due = old.due_date if command.due_date is Unset.VALUE else _date(command.due_date, "due_date")
        status = old.status if command.status is Unset.VALUE else _status(command.status)
        now = self._now()
        completed = old.completed_at
        if status is not old.status:
            completed = now if status is Status.DONE else None
        task = replace(old, title=changed_title, description=description,
                       priority=priority, due_date=due, status=status,
                       updated_at=now, completed_at=completed)
        self._connection.execute(
            "UPDATE tasks SET title = ?, description = ?, priority = ?, due_date = ?, "
            "status = ?, updated_at = ?, completed_at = ? WHERE id = ?",
            (task.title, task.description, task.priority.value,
             due.isoformat() if due is not None else None,
             status.value, now.isoformat(), completed.isoformat() if completed else None,
             str(task.id)),
        )
        return task

    @audited
    def set_priority(self, task_id: UUID, priority: Priority) -> Task:
        return self.update_task(task_id, UpdateTask(priority=priority))

    @audited
    def set_due_date(self, task_id: UUID, due_date: date | None) -> Task:
        return self.update_task(task_id, UpdateTask(due_date=due_date))

    @audited
    def set_status(self, task_id: UUID, status: Status) -> Task:
        return self.update_task(task_id, UpdateTask(status=status))

    @audited
    def delete_task(self, task_id: UUID) -> DeletedTask:
        self.get_task(task_id)
        self._connection.execute("DELETE FROM tasks WHERE id = ?", (str(task_id),))
        return DeletedTask(task_id)

    @audited
    def link_task(self, task_id: UUID, note_id: UUID) -> Task:
        """Replace the source note, following the owner-approved convention."""
        identifier(note_id, "note_id")
        return self._set_note(task_id, note_id)

    @audited
    def unlink_task(self, task_id: UUID) -> Task:
        return self._set_note(task_id, None)

    @audited
    def tasks_for_note(self, note_id: UUID) -> list[Task]:
        self._require_note(note_id)
        return [task for task in self.list_tasks() if task.note_id == note_id]

    def _require_note(self, note_id: UUID) -> None:
        identifier(note_id, "note_id")
        if self._connection.execute(
            "SELECT id FROM notes WHERE id = ?", (str(note_id),),
        ).fetchone() is None:
            raise NoteNotFoundError(note_id)

    def _set_note(self, task_id: UUID, note_id: UUID | None) -> Task:
        old = self.get_task(task_id)
        if note_id is not None:
            self._require_note(note_id)
        task = replace(old, note_id=note_id, updated_at=self._now())
        self._connection.execute(
            "UPDATE tasks SET note_id = ?, updated_at = ? WHERE id = ?",
            (str(note_id) if note_id else None, task.updated_at.isoformat(), str(task_id)),
        )
        return task

    @audited
    def list_tasks(
        self, *, status: Status | None = None, priority: Priority | None = None,
        due_from: date | None = None, due_to: date | None = None,
    ) -> list[Task]:
        """Order by creation time then UUID; inclusive ranges and intersected filters."""
        if status is not None:
            _status(status)
        if priority is not None:
            _priority(priority)
        _date(due_from, "due_from")
        _date(due_to, "due_to")
        if due_from is not None and due_to is not None and due_from > due_to:
            raise ValidationError("due date range starts after its end")
        rows = self._connection.execute("SELECT * FROM tasks ORDER BY created_at, id").fetchall()
        tasks = [self._decode(row) for row in rows]
        return [task for task in tasks
                if (status is None or task.status is status)
                and (priority is None or task.priority is priority)
                and (due_from is None or (task.due_date is not None and task.due_date >= due_from))
                and (due_to is None or (task.due_date is not None and task.due_date <= due_to))]

    @audited
    def search_tasks(self, query: str) -> list[Task]:
        needle = text(query, "text").casefold()
        return [task for task in self.list_tasks()
                if contains_literal(needle, task.title, task.description)]

    @audited
    def list_overdue(self, reference_date: date | None = None) -> list[Task]:
        reference = self._reference_date(reference_date)
        return [task for task in self.list_tasks() if _overdue(task, reference)]

    @audited
    def task_summary(self, reference_date: date | None = None) -> TaskSummary:
        reference = self._reference_date(reference_date)
        tasks = self.list_tasks()
        by_status = {status: 0 for status in Status}
        by_priority = {priority: 0 for priority in Priority}
        for task in tasks:
            by_status[task.status] += 1
            by_priority[task.priority] += 1
        return TaskSummary(by_status, by_priority, sum(_overdue(task, reference) for task in tasks))

    def _reference_date(self, value: date | None) -> date:
        if value is not None:
            _date(value, "reference_date")
            return value
        return self._now().astimezone(self._timezone).date()

    @staticmethod
    def _decode(row: sqlite3.Row) -> Task:
        return Task(
            UUID(row["id"]), UUID(row["note_id"]) if row["note_id"] is not None else None,
            row["title"], row["description"], Priority(row["priority"]), Status(row["status"]),
            date.fromisoformat(row["due_date"]) if row["due_date"] is not None else None,
            datetime.fromisoformat(row["created_at"]), datetime.fromisoformat(row["updated_at"]),
            datetime.fromisoformat(row["completed_at"]) if row["completed_at"] is not None else None,
        )
