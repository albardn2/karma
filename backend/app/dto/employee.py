from enum import Enum

import pydantic
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from typing import Optional, List
from app.dto.utc_datetime import UtcDateTime
from app.domains.attendance.rfid import normalize_rfid_code

class EmployeeRole(str, Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    OPERATOR = "employee"
    ACCOUNTANT = "accountant"
    DRIVER = "driver"
    SALES = "sales"

class EmployeeBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email_address: Optional[EmailStr] = None
    full_name: str
    phone_number: str
    full_address: Optional[str] = None
    identification: Optional[str] = None  # URL(s) or file path(s)
    notes: Optional[str] = None
    role: Optional[EmployeeRole] = None
    image: Optional[str] = None  # URL(s) or file path(s)
    # attendance card; unique among the company's live employees
    rfid_code: Optional[str] = None

    @pydantic.field_validator("rfid_code")
    def normalized_rfid_code(cls, v: Optional[str]) -> Optional[str]:
        return normalize_rfid_code(v)

class EmployeeCreate(EmployeeBase):
    """Fields required to create a new employee."""
    model_config = ConfigDict(extra="forbid")
    created_by_uuid: Optional[str] = None


class EmployeeUpdate(BaseModel):
    """All fields optional for partial updates."""
    model_config = ConfigDict(extra="forbid")

    email_address: Optional[EmailStr] = None
    full_name: Optional[str] = None
    phone_number: Optional[str] = None
    full_address: Optional[str] = None
    identification: Optional[str] = None
    notes: Optional[str] = None
    role: Optional[EmployeeRole] = None
    image: Optional[str] = None
    # explicit null removes the card
    rfid_code: Optional[str] = None
    is_deleted: Optional[bool] = None

    @pydantic.field_validator("rfid_code")
    def normalized_rfid_code(cls, v: Optional[str]) -> Optional[str]:
        return normalize_rfid_code(v)

class EmployeeRead(EmployeeBase):
    model_config = ConfigDict(from_attributes=True,extra="forbid")

    uuid: str
    created_by_uuid: Optional[str] = None
    created_at: UtcDateTime
    is_deleted: bool

class EmployeeListParams(BaseModel):
    """Pagination parameters for listing employees."""
    model_config = ConfigDict(extra="forbid")
    uuid: Optional[str] = None
    phone_number: Optional[str] = None
    email_address: Optional[EmailStr] = None
    full_name: Optional[str] = None
    role: Optional[EmployeeRole] = None
    rfid_code: Optional[str] = None
    page: int = Field(1, gt=0, description="Page number, starting from 1")
    per_page: int = Field(20, gt=0, le=100, description="Items per page, max 100")


class EmployeePage(BaseModel):
    """Paginated employee list response."""
    model_config = ConfigDict(extra="forbid")

    employees: List[EmployeeRead] = Field(..., description="List of employees on this page")
    total_count: int = Field(..., description="Total number of employees")
    page: int = Field(..., description="Current page number")
    per_page: int = Field(..., description="Number of items per page")
    pages: int = Field(..., description="Total number of pages")
