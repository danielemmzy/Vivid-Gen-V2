"""Deterministic SQL statement counting for performance regression tests.

Why this exists: the N+1 investigation needs a stable way to prove that a read
endpoint issues a *fixed* number of SQL statements no matter how many child
rows a project has. Wall-clock timings are noisy on a shared dev machine, but
statement counts are exact and catch a loop that re-queries per row.

Usage:

    from tests.query_counter import capture_queries

    with capture_queries(db_engine) as log:
        payload = await list_projects(user_id=OWNER, session=session)
    assert log.total == 3
    assert log.counts  # Counter of normalized statements

The listener is attached to the sync engine behind the async engine (SQLAlchemy
fires `before_cursor_execute` there) and is always removed afterwards, so a
test failure cannot leak the listener into other tests.
"""
from __future__ import annotations

import re
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

from sqlalchemy import event

_WHITESPACE = re.compile(r"\s+")
# asyncpg renders bound parameters as $1, $2…; collapse them so the same
# statement shape is grouped together regardless of the values.
_PLACEHOLDER = re.compile(r"\$\d+")

# Statements the test harness itself issues (savepoint bookkeeping from the
# rolled-back-transaction fixtures) are noise, not app queries.
_HARNESS_PREFIXES = (
    "SAVEPOINT",
    "RELEASE SAVEPOINT",
    "ROLLBACK TO SAVEPOINT",
)


def normalize(statement: str) -> str:
    """Collapse whitespace and literal values so counts group by query shape."""
    collapsed = _WHITESPACE.sub(" ", statement).strip()
    collapsed = _PLACEHOLDER.sub("$", collapsed)
    return collapsed


@dataclass
class QueryLog:
    """Ordered log of executed statements plus convenience counters."""

    statements: list[str] = field(default_factory=list)
    # Rows each statement produced (SELECT) or affected (DML). asyncpg reports a
    # real rowcount for both, so `total_rows` is the deterministic measure of
    # "how much data did this code path move" — the thing that separates a
    # fixed-shape query from one that reloads a whole table.
    rows: list[tuple[str, int]] = field(default_factory=list)
    _ignored: int = 0

    def clear(self) -> None:
        self.statements.clear()
        self.rows.clear()
        self._ignored = 0

    def _record(self, statement: str, rowcount: int | None) -> None:
        normalized = normalize(statement)
        if normalized.upper().startswith(_HARNESS_PREFIXES):
            self._ignored += 1
            return
        self.statements.append(normalized)
        self.rows.append((normalized, max(0, rowcount or 0)))

    @property
    def total(self) -> int:
        return len(self.statements)

    @property
    def total_rows(self) -> int:
        """Rows read or written across every statement in the capture."""
        return sum(count for _sql, count in self.rows)

    @property
    def counts(self) -> Counter[str]:
        return Counter(self.statements)

    def rows_matching(self, fragment: str) -> int:
        needle = fragment.lower()
        return sum(count for sql, count in self.rows if needle in sql.lower())

    def statements_matching(self, fragment: str) -> list[str]:
        needle = fragment.lower()
        return [sql for sql in self.statements if needle in sql.lower()]

    def summary(self, limit: int = 12) -> str:
        lines = [f"total statements: {self.total}, total rows: {self.total_rows}"]
        for sql, count in self.counts.most_common(limit):
            lines.append(f"  x{count}  {sql[:160]}")
        return "\n".join(lines)


def _resolve_sync_target(target: Any) -> Any:
    """Map an AsyncEngine / AsyncConnection / AsyncSession to a sync target.

    SQLAlchemy refuses to register synchronous events on the async wrappers:
    "Apply synchronous listeners to the AsyncSession.sync_session." In a
    fixture where the session is bound to an explicit connection, the sync
    connection itself is the correct listening point (the engine behind it may
    own several connections).
    """
    session = getattr(target, "sync_session", None)
    if session is not None:
        target = session.bind if session.bind is not None else target
    sync_connection = getattr(target, "sync_connection", None)
    if sync_connection is not None:
        return sync_connection
    return getattr(target, "sync_engine", target)


@contextmanager
def capture_queries(target: Any) -> Iterator[QueryLog]:
    """Record every SQL statement executed through `target`.

    `target` may be an async engine, an async connection, an async session, or
    a plain sync engine/connection. The listener is attached to the underlying
    sync object so it works with both `create_async_engine` and the fixtures
    that bind a session to a connection.
    """
    log = QueryLog()
    sync_target = _resolve_sync_target(target)

    def _before_cursor_execute(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        log._record(statement, None)

    def _after_cursor_execute(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        # `cursor.rowcount` is populated for both SELECT and DML with asyncpg.
        # Patch the placeholder row recorded by the before-hook in place.
        if log.rows and log.rows[-1][0] == normalize(statement):
            log.rows[-1] = (normalize(statement), max(0, cursor.rowcount or 0))
        elif statement and not normalize(statement).upper().startswith(_HARNESS_PREFIXES):
            log.rows.append((normalize(statement), max(0, cursor.rowcount or 0)))

    event.listen(sync_target, "before_cursor_execute", _before_cursor_execute)
    event.listen(sync_target, "after_cursor_execute", _after_cursor_execute)
    try:
        yield log
    finally:
        event.remove(sync_target, "before_cursor_execute", _before_cursor_execute)
        event.remove(sync_target, "after_cursor_execute", _after_cursor_execute)
