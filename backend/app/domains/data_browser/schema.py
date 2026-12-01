"""Table and column specs for the Data Browser, built from the ORM metadata.

Everything the Data Browser can touch is derived here from two inputs: the
SQLAlchemy tables in models/common.py and the allowlist in config.py. The query
builder only ever resolves names through these specs, so a table or column that
is not here cannot appear in a query — that is the SQL-injection boundary for
identifiers (values are bound parameters, see query.py).
"""
import re
from dataclasses import dataclass, field
from typing import Optional

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, Date, DateTime, Float, Integer, Numeric, String, Table, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSON, JSONB

from app.domains.data_browser import config
from models.base import Base
import models.common  # noqa: F401  (registers every table on Base.metadata)

TEXT, NUMBER, DATE, DATETIME, BOOL = "text", "number", "date", "datetime", "bool"
JSON_, ARRAY_, GEOMETRY = "json", "array", "geometry"

# Operators allowed per column category. Categories missing here (json, array,
# geometry) are display-only: they cannot be filtered or sorted on.
OPERATORS = {
    TEXT: ["eq", "ne", "contains", "starts_with", "in", "is_empty", "is_not_empty"],
    NUMBER: ["eq", "ne", "gt", "lt", "between", "in", "is_empty", "is_not_empty"],
    DATE: ["eq", "ne", "gt", "lt", "between", "in", "is_empty", "is_not_empty"],
    DATETIME: ["eq", "ne", "gt", "lt", "between", "in", "is_empty", "is_not_empty"],
    BOOL: ["eq", "is_empty", "is_not_empty"],
}

_SENSITIVE = [re.compile(p, re.IGNORECASE) for p in config.GLOBAL_EXCLUDED_COLUMN_PATTERNS]


def _category(column) -> str:
    t = column.type
    # order matters: ARRAY/JSON before the generic checks, DateTime before Date
    if isinstance(t, Geometry):
        return GEOMETRY
    if isinstance(t, ARRAY):
        return ARRAY_
    if isinstance(t, (JSON, JSONB)):
        return JSON_
    if isinstance(t, Boolean):
        return BOOL
    if isinstance(t, DateTime):
        return DATETIME
    if isinstance(t, Date):
        return DATE
    if isinstance(t, (Integer, Float, Numeric)):
        return NUMBER
    if isinstance(t, (String, Text)):
        return TEXT
    # an unknown type is shown as text but cannot be filtered or sorted
    return JSON_


def is_sensitive(column_name: str) -> bool:
    return any(p.search(column_name) for p in _SENSITIVE)


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    category: str
    column: object = field(repr=False, compare=False)

    @property
    def operators(self) -> list:
        return OPERATORS.get(self.category, [])

    @property
    def filterable(self) -> bool:
        return bool(self.operators)

    @property
    def sortable(self) -> bool:
        return self.filterable


@dataclass(frozen=True)
class TableSpec:
    name: str
    label: str
    table: Table = field(repr=False, compare=False)
    columns: tuple  # ColumnSpec, in table definition order
    primary_key: tuple  # column names

    def column(self, name: str) -> Optional[ColumnSpec]:
        for c in self.columns:
            if c.name == name:
                return c
        return None


def _build_spec(name: str, entry: dict) -> TableSpec:
    table = Base.metadata.tables.get(name)
    if table is None:
        raise RuntimeError(f"Data Browser config names table {name!r}, which is not an ORM table")
    if "account_uuid" not in table.c:
        # without it the rows cannot be limited to the caller's company
        raise RuntimeError(f"Data Browser table {name!r} has no account_uuid column")
    hidden = set(entry.get("exclude_columns", []))
    unknown = hidden - set(table.c.keys())
    if unknown:
        raise RuntimeError(f"Data Browser table {name!r} excludes unknown columns {sorted(unknown)}")
    columns = tuple(
        ColumnSpec(name=c.name, category=_category(c), column=c)
        for c in table.columns
        if c.name not in hidden and not is_sensitive(c.name)
    )
    primary_key = tuple(c.name for c in table.primary_key.columns)
    return TableSpec(
        name=name,
        label=entry.get("label") or name,
        table=table,
        columns=columns,
        primary_key=primary_key,
    )


# Built once at import, so a bad config fails at startup rather than on first use.
TABLE_SPECS = {name: _build_spec(name, entry) for name, entry in config.TABLES.items()}


def get_spec(name: str) -> Optional[TableSpec]:
    return TABLE_SPECS.get(name)
