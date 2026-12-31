from pydantic import AliasChoices, AliasPath, BaseModel, ConfigDict, Field
from typing import Literal, Optional, List
from app.dto.utc_datetime import CalendarDay, UtcDateTime
from app.dto.stock_reason import StockReason
from app.dto.common_enums import UnitOfMeasure, Currency

class InventoryBase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    created_by_uuid: Optional[str] = None
    material_uuid: str
    warehouse_uuid: Optional[str] = None
    notes: Optional[str] = None
    lot_id: Optional[str] = None
    expiration_date: Optional[CalendarDay] = None
    cost_per_unit: Optional[float] = Field(None)
    unit: UnitOfMeasure
    current_quantity: Optional[float] = Field(None)
    original_quantity: Optional[float] = Field(None)
    is_active: bool = True
    currency: Optional[Currency]  = None

class InventoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    material_uuid: str
    warehouse_uuid: str

    created_by_uuid: Optional[str] = None
    notes: Optional[str] = None
    lot_id: Optional[str] = None
    expiration_date: Optional[CalendarDay] = None
    is_active: bool = True

class InventoryManualAdd(BaseModel):
    """Create a lot AND its opening quantity in one atomic request. Quantity on
    a lot only exists as inventory events, so a lot created without one is an
    invisible empty lot."""
    model_config = ConfigDict(extra="forbid")
    material_uuid: str
    warehouse_uuid: str
    quantity: float = Field(..., gt=0, description="Opening quantity, must be positive")
    notes: Optional[str] = None
    lot_id: Optional[str] = None
    expiration_date: Optional[CalendarDay] = None
    # Required: a lot of unknown cost drops out of every margin and stock value.
    # 0 is allowed and means the goods were free.
    cost_per_unit: float = Field(..., ge=0, allow_inf_nan=False)
    currency: Currency


class InventoryWriteOff(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: StockReason
    notes: Optional[str] = None


class InventoryUpdate(BaseModel):
    """Fields optional for partial updates."""
    model_config = ConfigDict(extra="forbid")
    warehouse_uuid: Optional[str] = None
    notes: Optional[str] = None
    expiration_date: Optional[CalendarDay] = None
    is_active: Optional[bool] = None

class InventoryRead(InventoryBase):
    model_config = ConfigDict(from_attributes=True, extra="forbid")
    uuid: str
    created_by_name: Optional[str] = None
    created_at: UtcDateTime
    is_deleted: bool
    total_original_cost: Optional[float] = None
    # the currency cost_per_unit/total_original_cost are reported in — set by
    # enrichment, not stored; distinct from the (unused) lot `currency` column
    cost_currency: Optional[Currency] = None
    # the cost comes from a batch whose output is not measured yet
    cost_is_estimated: bool = False
    material_name: Optional[str] = Field(
        None,
        validation_alias=AliasChoices("material_name", AliasPath("material", "name")))
    warehouse_name: Optional[str] = Field(
        None,
        validation_alias=AliasChoices("warehouse_name", AliasPath("warehouse", "name")))

class InventoryListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uuid : Optional[str] = None
    material_uuid: Optional[str] = None
    warehouse_uuid: Optional[str] = None
    is_active: Optional[bool] = None
    currency: Optional[Currency] = None
    current_quantity: Optional[float] = None
    original_quantity: Optional[float] = None
    # currency the computed costs are reported in (conversion at the rate
    # nearest each event's day); not a filter
    cost_currency: Optional[Currency] = None
    page: int = Field(1, gt=0)
    per_page: int = Field(20, gt=0, le=100)

class InventoryPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inventories: List[InventoryRead]
    total_count: int
    page: int
    per_page: int
    pages: int


class InventoryFIFOOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inventory_uuid: str
    material_uuid:str
    quantity: float



# --------------------------------------------------------------------------- #
# Stock by material: one row per material, its lots nested underneath
# --------------------------------------------------------------------------- #

class InventorySummaryParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    warehouse_uuid: Optional[str] = None
    # a MaterialType value; free text so an unknown type just matches nothing
    material_type: Optional[str] = None
    # matches material name or SKU, case-insensitive
    search: Optional[str] = None
    # true = only materials with stock, false = only materials without
    in_stock: Optional[bool] = None
    sort: Literal["name", "quantity"] = "name"
    cost_currency: Optional[Currency] = None
    page: int = Field(1, gt=0)
    per_page: int = Field(20, gt=0, le=100)


class InventorySummaryLot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    uuid: str
    lot_id: Optional[str] = None
    warehouse_uuid: Optional[str] = None
    warehouse_name: Optional[str] = None
    current_quantity: float
    original_quantity: float
    # date only, as stored: a Z would move the day for clients west of UTC
    expiration_date: Optional[str] = None
    created_at: UtcDateTime
    is_active: bool
    cost_per_unit: Optional[float] = None
    value: Optional[float] = None
    # the lot that sales and production draw from next (oldest lot with stock,
    # across every warehouse, the same order get_fifo_inventories_for_material uses)
    is_next_out: bool = False
    # the cost comes from a batch whose output is not measured yet
    cost_is_estimated: bool = False


class InventoryMaterialSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    material_uuid: str
    material_name: str
    sku: Optional[str] = None
    material_type: Optional[str] = None
    unit: Optional[str] = None
    on_hand: float
    lots_in_stock: int
    warehouses: int
    next_expiry: Optional[str] = None
    expired_lots: int
    expiring_soon_lots: int
    value: Optional[float] = None
    # some lot with stock has no knowable cost, so `value` understates the stock
    value_partial: bool = False
    lots: List[InventorySummaryLot]


class InventorySummaryTotals(BaseModel):
    model_config = ConfigDict(extra="forbid")
    materials: int
    materials_in_stock: int
    lots_in_stock: int
    expired_lots: int
    expiring_soon_lots: int


class InventorySummaryPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    materials: List[InventoryMaterialSummary]
    totals: InventorySummaryTotals
    # materials per type under the same filters, minus the type filter (the tabs)
    type_counts: dict[str, int]
    expiring_soon_days: int
    cost_currency: Currency
    total_count: int
    page: int
    per_page: int
    pages: int
