"""Request bodies for the read-only Data Browser (/data-browser).

Shapes only. Whether a column, operator or value is acceptable depends on the
table, so that is checked against the table's spec in
app/domains/data_browser/query.py, which answers 400 with a specific message.
"""
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.domains.data_browser import config


class FilterCondition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column: str
    op: str
    # one value for eq/ne/gt/lt/contains/starts_with; `values` for in (any count)
    # and between (exactly two); neither for is_empty/is_not_empty
    value: Optional[Any] = None
    values: Optional[List[Any]] = None


class SortItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column: str
    dir: Literal["asc", "desc"] = "asc"


class DataBrowserQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # columns to return, in display order; omitted = every visible column
    columns: Optional[List[str]] = None
    filters: List[FilterCondition] = []
    sort: List[SortItem] = []
    page: int = Field(default=1, ge=1)
    # Not bounded here on purpose: the server clamps it to config.MAX_ROWS rather
    # than rejecting, and reports the value it actually used.
    per_page: int = Field(default=config.DEFAULT_PER_PAGE, ge=1)
