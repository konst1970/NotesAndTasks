"""Shared note operations backed by local SQLite storage."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
import json
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4


@dataclass(frozen=True)
class CreateNote:
    title: str | None = None
    content: str = ""
    tags: Sequence[str] = ()


class _Unset(Enum):
    VALUE = "unset"


@dataclass(frozen=True)
class UpdateNote:
    """Only supplied fields change; an explicit null is invalid."""

    title: str | _Unset = _Unset.VALUE
    content: str | _Unset = _Unset.VALUE
    tags: Sequence[str] | _Unset = _Unset.VALUE


@dataclass(frozen=True)
class Note:
    id: UUID
    title: str
    content: str
    tags: tuple[str, ...]
    created_at: datetime
    updated_at: datetime
    archived: bool = False


@dataclass(frozen=True)
class DeletedNote:
    id: UUID


class ValidationError(ValueError):
    """An invalid command was rejected before mutating domain state."""


class NotFoundError(LookupError):
    """An addressed note does not exist; domain data remains unchanged."""

    def __init__(self, note_id: UUID):
        self.note_id = note_id
        super().__init__(f"note not found: {note_id}")


def _title(value: str | None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("title must be a non-blank string")
    return value.strip()


def _content(value: str) -> str:
    if not isinstance(value, str):
        raise ValidationError("content must be a string")
    return value


def _tags(values: Sequence[str]) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise ValidationError("tags must be a collection of strings")
    normalized = set()
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValidationError("tags must contain non-blank strings")
        normalized.add(value.strip().casefold())
    return tuple(sorted(normalized))


class NotesService:
    """Common service boundary; adapters must use these operations.

    The caller supplies a local database path and closes the service when done.
    Tags are stored as a sorted tuple of trimmed, casefolded unique strings.
    Reads return detached immutable records; all writes use SQLite transactions.
    """

    def __init__(
        self, database: str | Path, *,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._clock = clock
        self._connection = sqlite3.connect(database)
        self._connection.row_factory = sqlite3.Row
        with self._connection:
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS notes ("
                "id TEXT PRIMARY KEY, title TEXT NOT NULL, content TEXT NOT NULL, "
                "tags TEXT NOT NULL, created_at TEXT NOT NULL, "
                "updated_at TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0 "
                "CHECK (archived IN (0, 1)))"
            )

    def close(self) -> None:
        self._connection.close()

    def create_note(self, command: CreateNote) -> Note:
        if not isinstance(command, CreateNote):
            raise ValidationError("command must be a CreateNote")
        title = _title(command.title)
        content = _content(command.content)
        tags = _tags(command.tags)
        now = self._now()
        note = Note(uuid4(), title, content, tags, now, now)
        with self._connection:
            self._connection.execute(
                "INSERT INTO notes "
                "(id, title, content, tags, created_at, updated_at, archived) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (str(note.id), note.title, note.content, json.dumps(note.tags),
                 now.isoformat(), now.isoformat(), 0),
            )
        return note

    def get_note(self, note_id: UUID) -> Note:
        if not isinstance(note_id, UUID):
            raise ValidationError("note_id must be a UUID")
        row = self._connection.execute(
            "SELECT * FROM notes WHERE id = ?", (str(note_id),),
        ).fetchone()
        if row is None:
            raise NotFoundError(note_id)
        return self._decode(row)

    def delete_note(self, note_id: UUID) -> DeletedNote:
        with self._connection:
            self.get_note(note_id)
            self._connection.execute("DELETE FROM notes WHERE id = ?", (str(note_id),))
        return DeletedNote(note_id)

    def update_note(self, note_id: UUID, command: UpdateNote) -> Note:
        if not isinstance(command, UpdateNote):
            raise ValidationError("command must be an UpdateNote")
        with self._connection:
            old = self.get_note(note_id)
            title = old.title if command.title is _Unset.VALUE else _title(command.title)
            content = old.content if command.content is _Unset.VALUE else _content(command.content)
            tags = old.tags if command.tags is _Unset.VALUE else _tags(command.tags)
            note = replace(old, title=title, content=content, tags=tags, updated_at=self._now())
            self._connection.execute(
                "UPDATE notes SET title = ?, content = ?, tags = ?, updated_at = ? "
                "WHERE id = ?",
                (note.title, note.content, json.dumps(note.tags),
                 note.updated_at.isoformat(), str(note.id)),
            )
        return note

    def list_notes(self, *, include_archived: bool = False) -> list[Note]:
        """Order by creation timestamp ascending, then UUID as tie-breaker."""
        if not isinstance(include_archived, bool):
            raise ValidationError("include_archived must be a boolean")
        rows = self._connection.execute(
            "SELECT * FROM notes WHERE (? OR archived = 0) ORDER BY created_at, id",
            (include_archived,),
        ).fetchall()
        return [self._decode(row) for row in rows]

    def search_notes(
        self, text: str, *, tag: str | None = None, include_archived: bool = False,
    ) -> list[Note]:
        """Match literal Unicode text in title/content, preserving list order."""
        if not isinstance(text, str):
            raise ValidationError("text must be a string")
        needle = text.casefold()
        normalized_tag = None if tag is None else _tags((tag,))[0]
        return [
            note for note in self.list_notes(include_archived=include_archived)
            if (needle in note.title.casefold() or needle in note.content.casefold())
            and (normalized_tag is None or normalized_tag in note.tags)
        ]

    def archive_note(self, note_id: UUID) -> Note:
        return self._set_archived(note_id, True)

    def restore_note(self, note_id: UUID) -> Note:
        return self._set_archived(note_id, False)

    def add_tag(self, note_id: UUID, tag: str) -> Note:
        note = self.get_note(note_id)
        tags = _tags((*note.tags, tag))
        return self.update_note(note_id, UpdateNote(tags=tags))

    def remove_tag(self, note_id: UUID, tag: str) -> Note:
        """Remove by trimmed, case-insensitive identity, as approved by the owner."""
        note = self.get_note(note_id)
        normalized = _tags((tag,))[0]
        return self.update_note(
            note_id, UpdateNote(tags=tuple(value for value in note.tags if value != normalized)),
        )

    def _set_archived(self, note_id: UUID, archived: bool) -> Note:
        with self._connection:
            note = replace(self.get_note(note_id), archived=archived, updated_at=self._now())
            self._connection.execute(
                "UPDATE notes SET archived = ?, updated_at = ? WHERE id = ?",
                (int(archived), note.updated_at.isoformat(), str(note.id)),
            )
        return note

    @staticmethod
    def _decode(row: sqlite3.Row) -> Note:
        return Note(
            UUID(row["id"]), row["title"], row["content"], tuple(json.loads(row["tags"])),
            datetime.fromisoformat(row["created_at"]),
            datetime.fromisoformat(row["updated_at"]), bool(row["archived"]),
        )

    def _now(self) -> datetime:
        now = self._clock()
        if not isinstance(now, datetime) or now.utcoffset() is None:
            raise ValidationError("clock must return a timezone-aware datetime")
        return now.astimezone(timezone.utc)
