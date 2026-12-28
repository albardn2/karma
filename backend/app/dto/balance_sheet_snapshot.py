from datetime import date, datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.dto.common_enums import Currency


class BalanceSheetSnapshotCreate(BaseModel):
    """Save the balance sheet as of a day. It replaces any earlier save of the
    same month. Cash and debt are the figures the user typed, in target_currency."""
    model_config = ConfigDict(extra="forbid")
    created_by_uuid: Optional[str] = None
    as_of: date = Field(lt=date.max)
    target_currency: Currency = Currency.USD
    # JSON bodies may carry NaN/Infinity, which the saved sheet cannot store
    cash: float = Field(0.0, allow_inf_nan=False)
    debt: float = Field(0.0, allow_inf_nan=False)


class BalanceSheetSnapshotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    uuid: str
    month: str
    as_of: date
    input_currency: str
    cash: float
    debt: float
    created_by_uuid: Optional[str] = None
    created_by_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    # the sheet in the currency asked for (None if it could not be converted
    # into that currency when it was saved)
    sheet: Optional[dict[str, Any]] = None
    replaced: Optional[bool] = None


class BalanceSheetSnapshotListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_currency: Currency = Currency.USD
    page: int = Field(1, ge=1)
    per_page: int = Field(24, ge=1, le=120)


class BalanceSheetSnapshotPage(BaseModel):
    snapshots: list[BalanceSheetSnapshotRead]
    total: int
    page: int
    per_page: int
