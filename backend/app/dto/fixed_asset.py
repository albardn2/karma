from pydantic import BaseModel, ConfigDict, Field
from typing import Optional, List
from app.dto.utc_datetime import CalendarDay, UtcDateTime
from app.dto.common_enums import Currency

class FixedAssetBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name:                         str
    description:                  Optional[str] = None
    purchase_date:                Optional[CalendarDay] = None
    annual_depreciation_rate:     float  # percentage
    purchase_order_item_uuid:     Optional[str] = None
    material_uuid:                Optional[str] = None
    quantity:                     Optional[float] = None
    price_per_unit:              Optional[float] = None
    # Required when entered by hand; taken from the purchase order item otherwise.
    currency:                     Optional[Currency] = None



class FixedAssetCreate(FixedAssetBase):
    model_config = ConfigDict(extra="forbid")
    """Fields required to create a new fixed asset."""
    created_by_uuid: Optional[str] = None
    # A negative rate, price or quantity would make the value grow or start below zero.
    annual_depreciation_rate:     float = Field(..., ge=0)
    quantity:                     Optional[float] = Field(None, gt=0)
    price_per_unit:               Optional[float] = Field(None, ge=0)

class FixedAssetUpdate(BaseModel):
    """All fields optional for partial updates."""
    model_config = ConfigDict(extra="forbid")

    name:                         Optional[str]     = None
    description:                  Optional[str]     = None
    purchase_date:                Optional[CalendarDay] = None
    annual_depreciation_rate:     Optional[float]   = Field(None, ge=0)
    quantity:                     Optional[float]   = Field(None, gt=0)
    price_per_unit:              Optional[float]   = Field(None, ge=0)
    currency:                     Optional[Currency] = None

class FixedAssetRead(FixedAssetBase):
    model_config = ConfigDict(from_attributes=True,extra="forbid")
    uuid:            str
    created_by_uuid: Optional[str] = None
    created_at:      UtcDateTime
    is_deleted:      bool
    unit:           Optional[str] = None
    quantity:        float
    price_per_unit: float
    currency:       str
    total_price:   float
    current_value: float


class FixedAssetListParams(BaseModel):
    """Pagination and optional filters for listing fixed assets."""
    model_config = ConfigDict(extra="forbid")

    page:                     int  = Field(1, gt=0, description="Page number (>=1)")
    per_page:                 int  = Field(20, gt=0, le=100, description="Items per page (<=100)")
    uuid :                Optional[str] = None
    purchase_order_item_uuid: Optional[str] = None
    material_uuid:            Optional[str] = None
    name:                Optional[str] = None

class FixedAssetPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fixed_assets: List[FixedAssetRead] = Field(..., description="Fixed assets on this page")
    total_count:   int                 = Field(..., description="Total number of assets")
    page:          int                 = Field(..., description="Current page number")
    per_page:      int                 = Field(..., description="Items per page")
    pages:         int                 = Field(..., description="Total pages available")
