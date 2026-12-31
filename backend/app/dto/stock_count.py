from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.dto.common_enums import Currency
from app.dto.stock_reason import StockReason
from app.dto.utc_datetime import UtcDateTime


class StockCountStatus(str, Enum):
    OPEN = "open"
    POSTED = "posted"
    REVERSED = "reversed"
    CANCELLED = "cancelled"


class StockCountCreate(BaseModel):
    """Which materials to count: named ones, whole types, or (neither) every
    material that has ever been stocked."""
    model_config = ConfigDict(extra="forbid")
    created_by_uuid: Optional[str] = None
    warehouse_uuid: str
    material_uuids: Optional[List[str]] = None
    material_types: Optional[List[str]] = None
    notes: Optional[str] = None

    @model_validator(mode="after")
    def one_selection(self):
        if self.material_uuids and self.material_types:
            raise ValueError("Choose materials by type or by hand, not both")
        if self.material_uuids == [] or self.material_types == []:
            raise ValueError("Choose at least one material")
        return self


class CountEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line_uuid: str
    # null clears the entry: the material goes back to "not counted"
    counted_quantity: Optional[float] = Field(ge=0, allow_inf_nan=False)
    notes: Optional[str] = None


class CountEntries(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: List[CountEntry] = Field(min_length=1)


class ReviewEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line_uuid: str
    reason: Optional[StockReason] = None
    is_skipped: Optional[bool] = None
    cost_per_unit: Optional[float] = Field(None, ge=0, allow_inf_nan=False)
    currency: Optional[Currency] = None


class ReviewEntries(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: List[ReviewEntry] = Field(min_length=1)


class StockCountLineRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    uuid: str
    material_uuid: str
    material_name: Optional[str] = None
    material_type: Optional[str] = None
    sku: Optional[str] = None
    unit: Optional[str] = None
    counted_quantity: Optional[float] = None
    counted_at: Optional[UtcDateTime] = None
    notes: Optional[str] = None
    is_skipped: bool = False
    # other warehouses holding this material: it is counted in all of them together
    also_in_warehouses: List[str] = []


class ReviewLine(StockCountLineRead):
    system_quantity: Optional[float] = None
    vehicle_quantity: Optional[float] = None
    expected_quantity: Optional[float] = None
    difference: Optional[float] = None
    cost_per_unit: Optional[float] = None
    value: Optional[float] = None
    reason: Optional[StockReason] = None
    entered_cost_per_unit: Optional[float] = None
    entered_currency: Optional[Currency] = None
    # codes that stop the count being posted (see StockCountDomain.PROBLEMS)
    problems: List[str] = []
    estimated_process_uuids: List[str] = []


class StockCountRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    uuid: str
    created_at: UtcDateTime
    created_by_name: Optional[str] = None
    warehouse_uuid: str
    warehouse_name: Optional[str] = None
    status: StockCountStatus
    notes: Optional[str] = None
    posted_at: Optional[UtcDateTime] = None
    posted_by_name: Optional[str] = None
    reversed_at: Optional[UtcDateTime] = None
    total_lines: int
    counted_lines: int


class StockCountDetail(StockCountRead):
    lines: List[StockCountLineRead]


class StockCountReview(StockCountRead):
    cost_currency: Currency
    lines: List[ReviewLine]
    total_value: float
    # differences whose cost is unknown, so total_value leaves them out
    uncosted_lines: int
    can_post: bool


class StockCountPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stock_counts: List[StockCountRead]
    total_count: int
    page: int
    per_page: int
    pages: int


class StockCountListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Optional[StockCountStatus] = None
    warehouse_uuid: Optional[str] = None
    page: int = Field(1, gt=0)
    per_page: int = Field(20, gt=0, le=100)
