"""Shared validation, clock and local SQLite infrastructure for core services."""

from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4


class ValidationError(ValueError):
    """An invalid input was rejected before mutating domain state."""


class Unset(Enum):
    VALUE = "unset"


def title(value: str | None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("title must be a non-blank string")
    return value.strip()


def text(value: str, field: str) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a string")
    return value


def identifier(value: UUID, field: str) -> UUID:
    if not isinstance(value, UUID):
        raise ValidationError(f"{field} must be a UUID")
    return value


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def contains_literal(needle: str, *fields: str) -> bool:
    """Match an already casefolded literal against Unicode text fields."""
    return any(needle in value.casefold() for value in fields)


class SQLiteService:
    """Own one connection and a replaceable UTC clock; close after use."""

    def __init__(
        self, database: str | Path, *, clock: Callable[[], datetime] = utc_now,
        audit_clock: Callable[[], datetime] = utc_now,
        connection: sqlite3.Connection | None = None,
    ) -> None:
        self._clock = clock
        self._audit_clock = audit_clock
        self._audit_active = False
        self._audit_entity_ids: set[UUID] = set()
        self._audit_event_ids: set[UUID] = set()
        self._owns_connection = connection is None
        self._connection = sqlite3.connect(database) if connection is None else connection
        self._connection.row_factory = sqlite3.Row
        if not self._owns_connection:
            return  # Borrow an already initialized connection without committing its work.
        self._connection.execute("PRAGMA foreign_keys = ON")
        with self._connection:
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS notes ("
                "id TEXT PRIMARY KEY, title TEXT NOT NULL, content TEXT NOT NULL, "
                "tags TEXT NOT NULL, created_at TEXT NOT NULL, "
                "updated_at TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0 "
                "CHECK (archived IN (0, 1)))"
            )
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS events ("
                "id TEXT PRIMARY KEY, kind TEXT NOT NULL, note_id TEXT NOT NULL, "
                "created_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING', "
                "UNIQUE (kind, note_id))"
            )
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS tasks ("
                "id TEXT PRIMARY KEY, note_id TEXT REFERENCES notes(id) ON DELETE SET NULL, "
                "title TEXT NOT NULL, description TEXT NOT NULL, priority TEXT NOT NULL, "
                "status TEXT NOT NULL, due_date TEXT, created_at TEXT NOT NULL, "
                "updated_at TEXT NOT NULL, completed_at TEXT)"
            )
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS audit_records ("
                "id TEXT PRIMARY KEY, timestamp TEXT NOT NULL, configuration TEXT NOT NULL, "
                "operation TEXT NOT NULL, outcome TEXT NOT NULL, correlation_id TEXT NOT NULL, "
                "entity_ids TEXT NOT NULL, event_ids TEXT NOT NULL, error_type TEXT, "
                "policy_decision TEXT, processing_status TEXT)"
            )

    def close(self) -> None:
        if self._owns_connection:
            self._connection.close()

    @contextmanager
    def transaction(self):
        """Commit an owned unit, or use a savepoint within the caller's transaction."""
        outer = self._connection.in_transaction
        name = "operation_" + uuid4().hex
        self._connection.execute(f"SAVEPOINT {name}" if outer else "BEGIN IMMEDIATE")
        try:
            yield
            if outer:
                self._connection.execute(f"RELEASE SAVEPOINT {name}")
            else:
                self._connection.commit()
        except BaseException:
            if outer:
                self._connection.execute(f"ROLLBACK TO SAVEPOINT {name}")
                self._connection.execute(f"RELEASE SAVEPOINT {name}")
            else:
                self._connection.rollback()
            raise

    def _now(self) -> datetime:
        now = self._clock()
        if not isinstance(now, datetime) or now.utcoffset() is None:
            raise ValidationError("clock must return a timezone-aware datetime")
        return now.astimezone(timezone.utc)
