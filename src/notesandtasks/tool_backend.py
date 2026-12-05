"""Structural application-tool contract, independent of transport and lifecycle."""

from typing import Protocol, runtime_checkable

from .audit import OperationContext


@runtime_checkable
class ToolBackend(Protocol):
    """Consume domain tools without owning a connection, event or transaction.

    Implementations need no common base class. Callers own session lifecycle;
    autonomous authorization belongs at the trusted execution boundary.
    """

    def schemas(self) -> list[dict]:
        """Return independent native function schemas for the domain tools."""
        ...

    def is_mutating(self, name: str) -> bool:
        """Classify a declared tool; raise ToolInputError for unknown tools."""
        ...

    def prepare(self, name: str, arguments: dict) -> dict:
        """Validate without executing; raise ToolInputError on invalid input.

        Returned values may be backend-specific. Pass original JSON arguments
        to execute, which performs its own validation before service execution.
        """
        ...

    def execute(self, name: str, arguments: dict, *, context: OperationContext | None = None) -> dict:
        """Return a JSON-compatible {ok, result} or {ok, error} outcome.

        Audit context is trusted caller metadata, never model arguments. An
        event owner must establish whether successful effects are committed.
        """
        ...
