"""Private durable audit metadata and atomic operation boundaries for the core."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import wraps
import json
from typing import Concatenate, ParamSpec, TypeVar
from uuid import UUID, uuid4

from .common import SQLiteService, ValidationError, identifier, text

_Service = TypeVar("_Service", bound=SQLiteService)
_Parameters = ParamSpec("_Parameters")
_Result = TypeVar("_Result")


class AuditError(RuntimeError):
    """An operation could not safely commit its audit evidence."""


@dataclass(frozen=True)
class OperationContext:
    configuration: str = "core"
    correlation_id: UUID = field(default_factory=uuid4)
    event_id: UUID | None = None
    policy_decision: str | None = None
    processing_status: str | None = None


_context: ContextVar[OperationContext | None] = ContextVar("operation_context", default=None)


@contextmanager
def operation_context(context: OperationContext) -> Iterator[OperationContext]:
    """Apply trusted caller metadata across service calls; always restore its scope."""
    if not isinstance(context, OperationContext):
        raise ValidationError("context must be an OperationContext")
    for name in ("configuration", "policy_decision", "processing_status"):
        value = getattr(context, name)
        if value is None and name != "configuration":
            continue
        if not text(value, name).strip():
            raise ValidationError(f"{name} must be non-blank")
    identifier(context.correlation_id, "correlation_id")
    if context.event_id is not None:
        identifier(context.event_id, "event_id")
    token = _context.set(context)
    try:
        yield context
    finally:
        _context.reset(token)


def _result_ids(result: object) -> set[UUID]:
    if isinstance(result, list):
        return {value for item in result for value in _result_ids(item)}
    value = getattr(result, "id", None)
    return {value} if isinstance(value, UUID) else set()


def _record(
    service: SQLiteService, context: OperationContext, stamp: datetime,
    operation: str, outcome: str, entity_ids: set[UUID], event_ids: set[UUID],
    error_type: str | None = None,
) -> None:
    # Record fixed metadata only: never command objects, result bodies or error messages.
    service._connection.execute(
        "INSERT INTO audit_records "
        "(id, timestamp, configuration, operation, outcome, correlation_id, "
        "entity_ids, event_ids, error_type, policy_decision, processing_status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (str(uuid4()), stamp.isoformat(), context.configuration, operation, outcome,
         str(context.correlation_id), json.dumps(sorted(str(value) for value in entity_ids)),
         json.dumps(sorted(str(value) for value in event_ids)), error_type,
         context.policy_decision, context.processing_status),
    )


def audited(
    operation: Callable[Concatenate[_Service, _Parameters], _Result],
) -> Callable[Concatenate[_Service, _Parameters], _Result]:
    """Own the outermost transaction, including success evidence and nested core calls."""
    @wraps(operation)
    def run(self: _Service, *args: _Parameters.args, **kwargs: _Parameters.kwargs) -> _Result:
        if self._audit_active:
            return operation(self, *args, **kwargs)
        try:
            stamp = self._audit_clock()
        except Exception as error:
            raise AuditError("audit clock is unavailable; operation was not executed") from error
        if not isinstance(stamp, datetime) or stamp.utcoffset() is None:
            raise AuditError("audit clock must return a timezone-aware datetime")
        stamp = stamp.astimezone(timezone.utc)
        context = _context.get() or OperationContext()
        associated_events = {context.event_id} if context.event_id is not None else set()
        self._audit_active = True
        self._audit_entity_ids = set()
        self._audit_event_ids = set()
        try:
            self._connection.execute("BEGIN IMMEDIATE")
            result = operation(self, *args, **kwargs)
            entities = self._audit_entity_ids | _result_ids(result)
            _record(self, context, stamp, operation.__name__, "SUCCESS", entities,
                    associated_events | self._audit_event_ids)
            self._connection.commit()
            return result
        except BaseException as error:
            self._connection.rollback()
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                _record(self, context, stamp, operation.__name__, "FAILURE", set(), associated_events,
                        type(error).__name__)
                self._connection.commit()
            except BaseException as audit_error:
                self._connection.rollback()
                raise AuditError("audit evidence could not be persisted; domain changes rolled back") from audit_error
            raise
        finally:
            self._audit_active = False
    return run
