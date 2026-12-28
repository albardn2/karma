from enum import Enum

from pydantic import BaseModel, ConfigDict, EmailStr
from typing import Optional, List
from app.dto.utc_datetime import UtcDateTime

from app.dto.common_enums import Currency
from app.dto.invoice import InvoiceStatus


# import your actual enum from wherever you define it
class ExpenseCategory(str, Enum):
    ELECTRICITY = "electricity"
    WATER = "water"
    RENT = "rent"
    MAINTENANCE = "maintenance"
    EQUIPMENT = "equipment"
    SUPPLIES = "supplies"
    TRAVEL = "travel"
    MEALS = "meals"
    EMPLOYEE_SALARIES = "employee_salaries"
    FUEL = "fuel"
    OTHER = "other"

class ExpenseBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: float
    currency: Currency
    category: ExpenseCategory
    vendor_uuid: Optional[str] = None
    trip_uuid: Optional[str] = None
    # the vehicle the cost belongs to; for a trip expense the domain derives it
    # from the trip's assigned vehicle, so a submitted value is ignored there
    vehicle_uuid: Optional[str] = None
    description: Optional[str] = None



class ExpenseCreate(ExpenseBase):
    """Fields required to create a new expense."""
    model_config = ConfigDict(extra="forbid")

    created_by_uuid: Optional[str] = None
    should_pay: Optional[bool] = False

class ExpenseUpdate(BaseModel):
    """All fields optional for partial updates."""
    model_config = ConfigDict(extra="forbid")

    vendor_uuid: Optional[str] = None
    trip_uuid: Optional[str] = None
    vehicle_uuid: Optional[str] = None
    category: Optional[ExpenseCategory] = None
    description: Optional[str] = None


class ExpenseRead(ExpenseBase):
    model_config = ConfigDict(from_attributes=True,extra="forbid")

    uuid: str
    created_by_uuid: Optional[str] = None
    status : InvoiceStatus
    is_paid: bool
    amount_due: float
    amount_paid: float
    created_at: UtcDateTime
    is_deleted: bool
    paid_at: Optional[UtcDateTime] = None

class ExpenseReadList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expenses: List[ExpenseRead]
    total_count: int

class ExpenseListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    uuid : Optional[str] = None
    vendor_uuid: Optional[str] = None
    trip_uuid:   Optional[str] = None
    vehicle_uuid: Optional[str] = None
    category:    Optional[ExpenseCategory] = None
    status :    Optional[InvoiceStatus] = None
    is_paid:    Optional[bool] = None
    start:       Optional[UtcDateTime] = None  # ISO timestamps in query
    end:         Optional[UtcDateTime] = None
    page:        int = 1
    per_page:    int = 20


class ExpensePage(BaseModel):
    """Paginated list response."""
    model_config = ConfigDict(extra="forbid")

    expenses: List[ExpenseRead]
    total_count: int
    page: int
    per_page: int
    pages: int


