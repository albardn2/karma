"""Run Data Browser statements on a read-only, time-limited connection.

Two layers keep this read-only, independent of the query builder:
  1. every statement runs inside `SET TRANSACTION READ ONLY`, so Postgres itself
     rejects any INSERT/UPDATE/DELETE/DDL — even from a superuser connection, and
     even if a bug ever let a write reach this module;
  2. the transaction is always rolled back, never committed.

Optionally, DATA_BROWSER_DATABASE_URI points this module at a separate Postgres
user that holds only SELECT grants, a third layer that needs an ops step in each
environment (not required — without it the API's own engine is used).

Timeouts are SET LOCAL from integer config constants (never from the request), so
they last for this transaction only and do not leak into the shared pool.
"""
import os
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from app.domains.data_browser import config
from app.entrypoint.routes.common.errors import ApiError
from app.utils.time_utils import utc_iso

try:  # psycopg2 is the driver everywhere; do not hard-fail at import without it
    from psycopg2.errors import QueryCanceled, LockNotAvailable
except ImportError:  # pragma: no cover
    class QueryCanceled(Exception):  # type: ignore[no-redef]
        pass

    class LockNotAvailable(Exception):  # type: ignore[no-redef]
        pass


class DataBrowserTimeout(ApiError):
    def __init__(self):
        super().__init__("Query took too long — add filters to narrow it down", status_code=400)


_ENGINE = None


def _engine():
    global _ENGINE
    if _ENGINE is None:
        url = os.getenv("DATA_BROWSER_DATABASE_URI", "").strip()
        if url:
            # small pool: an occasional IT tool, not a hot path
            _ENGINE = create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=2, pool_timeout=10)
        else:
            from app.adapters.unit_of_work.sqlalchemy_unit_of_work import DEFAULT_ENGINE
            _ENGINE = DEFAULT_ENGINE
    return _ENGINE


def is_timeout(exc: Exception) -> bool:
    return isinstance(getattr(exc, "orig", None), (QueryCanceled, LockNotAvailable))


@contextmanager
def readonly_connection(statement_timeout_ms: int):
    with _engine().connect() as conn:
        trans = conn.begin()
        try:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f"SET LOCAL statement_timeout = {int(statement_timeout_ms)}"))
            conn.execute(text(f"SET LOCAL lock_timeout = {int(config.LOCK_TIMEOUT_MS)}"))
            yield conn
        finally:
            # nothing here may ever be committed
            trans.rollback()


def jsonable(value):
    if isinstance(value, datetime):
        return utc_iso(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def run_query(built) -> tuple[int, list[dict]]:
    """(total matching rows, page of rows as dicts keyed by column name)."""
    try:
        with readonly_connection(config.STATEMENT_TIMEOUT_MS) as conn:
            total = conn.execute(built.count).scalar_one()
            result = conn.execute(built.select)
            rows = [
                {name: jsonable(row[i]) for i, name in enumerate(built.columns)}
                for row in result
            ]
    except OperationalError as exc:
        if is_timeout(exc):
            raise DataBrowserTimeout() from exc
        raise
    return total, rows


def run_counts(statements: dict) -> dict:
    """{table: count or None}. One slow table does not fail the list: each count runs
    in its own SAVEPOINT under COUNT_TIMEOUT_MS, and a timed-out one comes back None."""
    counts = {}
    with readonly_connection(config.COUNT_TIMEOUT_MS) as conn:
        for name, stmt in statements.items():
            savepoint = conn.begin_nested()
            try:
                counts[name] = conn.execute(stmt).scalar_one()
                savepoint.commit()  # releases the savepoint; the outer transaction still rolls back
            except OperationalError as exc:
                savepoint.rollback()
                if not is_timeout(exc):
                    raise
                counts[name] = None
    return counts
