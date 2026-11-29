"""Build the Data Browser's SELECT and COUNT from a validated request.

Pure: nothing here touches a database, so every rule is unit-testable by
compiling the statement (tests/domains/test_data_browser_query.py).

Injection boundary:
  - identifiers (table, column) are never taken from the request as text — they
    are looked up in the table's spec (schema.py) and the SQLAlchemy Column
    object is used. An unknown name is a 400, not a quoted identifier.
  - operators and sort directions are checked against fixed lists.
  - values are coerced to the column's type and always bound as parameters;
    LIKE wildcards in a value are escaped (autoescape) so `%` matches a literal %.
"""
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import Integer, and_, func, not_, or_, select

from app.domains.data_browser import config
from app.domains.data_browser.schema import (
    BOOL, DATE, DATETIME, GEOMETRY, NUMBER, TEXT, ColumnSpec, TableSpec,
)
from app.dto.data_browser import DataBrowserQuery, FilterCondition
from app.entrypoint.routes.common.errors import BadRequestError
from app.utils.time_utils import parse_client_iso

_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass
class BuiltQuery:
    select: object
    count: object
    columns: list  # column names returned, in order
    page: int
    per_page: int  # effective, after the MAX_ROWS clamp


def effective_per_page(requested: int) -> int:
    """The server's hard cap: whatever the client asks for, never more than MAX_ROWS."""
    return max(1, min(int(requested), config.MAX_ROWS))


# ---------------------------------------------------------------- values

def _coerce(col: ColumnSpec, raw):
    """One filter value as the Python type of its column, or a 400."""
    if raw is None:
        raise BadRequestError(f"Filter on {col.name!r} needs a value")
    try:
        if col.category == TEXT:
            if isinstance(raw, (dict, list)):
                raise ValueError
            return str(raw)
        if col.category == NUMBER:
            if isinstance(raw, bool):
                raise ValueError
            number = float(raw)
            if not math.isfinite(number):
                raise ValueError
            if isinstance(col.column.type, Integer):
                if number != int(number):
                    raise ValueError
                return int(number)
            return number
        if col.category == DATE:
            return date.fromisoformat(str(raw).strip()[:10])
        if col.category == DATETIME:
            return parse_client_iso(str(raw))
        if col.category == BOOL:
            if isinstance(raw, bool):
                return raw
            text = str(raw).strip().lower()
            if text in ("true", "1", "yes"):
                return True
            if text in ("false", "0", "no"):
                return False
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        pass
    raise BadRequestError(f"Invalid value for {col.name!r} ({col.category}): {raw!r}")


def _is_day(col: ColumnSpec, raw) -> bool:
    """A date-only value given for a timestamp column means the whole day."""
    return col.category == DATETIME and isinstance(raw, str) and bool(_DATE_ONLY.match(raw.strip()))


def _values(cond: FilterCondition, col: ColumnSpec, count: int = None) -> list:
    values = cond.values
    if values is None and cond.value is not None:
        values = cond.value if isinstance(cond.value, list) else [cond.value]
    if not values:
        raise BadRequestError(f"Filter {cond.op!r} on {col.name!r} needs a list of values")
    if count is not None and len(values) != count:
        raise BadRequestError(f"Filter {cond.op!r} on {col.name!r} needs exactly {count} values")
    if len(values) > config.MAX_IN_VALUES:
        raise BadRequestError(f"Filter on {col.name!r} has more than {config.MAX_IN_VALUES} values")
    return values


# ---------------------------------------------------------------- filters

def _condition(cond: FilterCondition, col: ColumnSpec):
    c = col.column
    op = cond.op
    if op not in col.operators:
        raise BadRequestError(f"Operator {op!r} is not allowed on {col.name!r} ({col.category})")

    if op == "is_empty":
        return or_(c.is_(None), c == "") if col.category == TEXT else c.is_(None)
    if op == "is_not_empty":
        return and_(c.isnot(None), c != "") if col.category == TEXT else c.isnot(None)

    if op == "in":
        return c.in_([_coerce(col, v) for v in _values(cond, col)])
    if op == "between":
        low_raw, high_raw = _values(cond, col, count=2)
        low, high = _coerce(col, low_raw), _coerce(col, high_raw)
        if _is_day(col, high_raw):
            # "between 1 Mar and 31 Mar" includes all of 31 Mar
            return and_(c >= low, c < high + timedelta(days=1))
        return c.between(low, high)

    if cond.values is not None:
        raise BadRequestError(f"Filter {op!r} on {col.name!r} takes a single value")
    raw = cond.value
    value = _coerce(col, raw)

    if op in ("contains", "starts_with"):
        if value == "":
            raise BadRequestError(f"Filter {op!r} on {col.name!r} needs a non-empty value")
        # case-insensitive; autoescape makes % and _ in the value literal
        return c.icontains(value, autoescape=True) if op == "contains" else c.istartswith(value, autoescape=True)

    if _is_day(col, raw):
        day_end = value + timedelta(days=1)
        if op == "eq":
            return and_(c >= value, c < day_end)
        if op == "ne":
            return or_(c < value, c >= day_end)
        if op == "gt":
            return c >= day_end
        if op == "lt":
            return c < value

    if op == "eq":
        return c == value
    if op == "ne":
        # SQL's <> drops NULLs; "not equal to X" should keep rows with no value
        return or_(c != value, c.is_(None))
    if op == "gt":
        return c > value
    if op == "lt":
        return c < value
    raise BadRequestError(f"Unknown operator {op!r}")  # pragma: no cover


def _resolve(spec: TableSpec, name: str, purpose: str) -> ColumnSpec:
    col = spec.column(name) if isinstance(name, str) else None
    if col is None:
        raise BadRequestError(f"Unknown column {name!r} for {purpose} on table {spec.name!r}")
    return col


# ---------------------------------------------------------------- build

def build_query(spec: TableSpec, request: DataBrowserQuery, account_uuid: str) -> BuiltQuery:
    if not account_uuid:
        # never run unscoped: the whole feature is "your company's rows"
        raise BadRequestError("No company scope for this request")
    if len(request.filters) > config.MAX_FILTERS:
        raise BadRequestError(f"At most {config.MAX_FILTERS} filters")
    if len(request.sort) > config.MAX_SORTS:
        raise BadRequestError(f"At most {config.MAX_SORTS} sort columns")

    # columns: requested subset in the requested order, else every visible column
    if request.columns:
        if len(set(request.columns)) != len(request.columns):
            raise BadRequestError("Duplicate column in columns")
        chosen = [_resolve(spec, n, "display") for n in request.columns]
    else:
        chosen = list(spec.columns)
    selected = [
        func.ST_AsText(c.column).label(c.name) if c.category == GEOMETRY else c.column.label(c.name)
        for c in chosen
    ]

    table = spec.table
    where = [table.c.account_uuid == account_uuid]
    for cond in request.filters:
        col = _resolve(spec, cond.column, "filter")
        if not col.filterable:
            raise BadRequestError(f"Column {col.name!r} ({col.category}) cannot be filtered")
        where.append(_condition(cond, col))

    order_by = []
    seen = set()
    for item in request.sort:
        col = _resolve(spec, item.column, "sort")
        if not col.sortable:
            raise BadRequestError(f"Column {col.name!r} ({col.category}) cannot be sorted")
        if col.name in seen:
            raise BadRequestError(f"Column {col.name!r} is sorted twice")
        if item.dir not in ("asc", "desc"):
            raise BadRequestError(f"Invalid sort direction {item.dir!r}")  # pragma: no cover (DTO)
        seen.add(col.name)
        order_by.append(col.column.asc() if item.dir == "asc" else col.column.desc())
    # stable pages: the primary key breaks every tie
    for pk in spec.primary_key:
        if pk not in seen:
            order_by.append(table.c[pk].asc())

    per_page = effective_per_page(request.per_page)
    page = request.page
    stmt = (
        select(*selected)
        .select_from(table)
        .where(*where)
        .order_by(*order_by)
        .limit(per_page)
        .offset((page - 1) * per_page)
    )
    count = select(func.count()).select_from(table).where(*where)
    return BuiltQuery(
        select=stmt,
        count=count,
        columns=[c.name for c in chosen],
        page=page,
        per_page=per_page,
    )


def count_rows(spec: TableSpec, account_uuid: str):
    """The table list's per-table row count, scoped to the caller's company."""
    if not account_uuid:
        raise BadRequestError("No company scope for this request")
    return select(func.count()).select_from(spec.table).where(spec.table.c.account_uuid == account_uuid)
