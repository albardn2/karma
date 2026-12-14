from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.dto.common_enums import Currency, UnitOfMeasure
from app.dto.utc_datetime import CalendarDay, UtcDateTime


class PaperWidth(int, Enum):
    """Roll widths of portable thermal printers. The printable width in dots
    (203 dpi) is what the client lays the invoice out at."""
    MM_58 = 58
    MM_80 = 80


PRINTABLE_DOTS = {PaperWidth.MM_58: 384, PaperWidth.MM_80: 576}


class InvoiceLanguage(str, Enum):
    ARABIC = "ar"
    ENGLISH = "en"
    # every label in both languages, e.g. "Total / المجموع"
    BOTH = "both"


class InvoiceTemplateFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=120)
    is_default: bool = False
    paper_width_mm: PaperWidth
    language: InvoiceLanguage
    company_name: Optional[str] = Field(None, max_length=200)
    company_name_ar: Optional[str] = Field(None, max_length=200)
    address: Optional[str] = None
    address_ar: Optional[str] = None
    phone: Optional[str] = Field(None, max_length=60)
    tax_id: Optional[str] = Field(None, max_length=60)
    commercial_register: Optional[str] = Field(None, max_length=60)
    industrial_register: Optional[str] = Field(None, max_length=60)
    industrial_decision: Optional[str] = Field(None, max_length=60)
    footer_text: Optional[str] = None
    footer_text_ar: Optional[str] = None
    show_customer: bool = True
    show_due_date: bool = False
    show_amount_due: bool = True
    show_notes: bool = False
    show_signature: bool = False
    print_merchant_copy: bool = False


class InvoiceTemplateCreate(InvoiceTemplateFields):
    created_by_uuid: Optional[str] = None


class InvoiceTemplateUpdate(BaseModel):
    """Partial update: only the fields sent change."""
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(None, min_length=1, max_length=120)
    is_default: Optional[bool] = None
    paper_width_mm: Optional[PaperWidth] = None
    language: Optional[InvoiceLanguage] = None
    company_name: Optional[str] = Field(None, max_length=200)
    company_name_ar: Optional[str] = Field(None, max_length=200)
    address: Optional[str] = None
    address_ar: Optional[str] = None
    phone: Optional[str] = Field(None, max_length=60)
    tax_id: Optional[str] = Field(None, max_length=60)
    commercial_register: Optional[str] = Field(None, max_length=60)
    industrial_register: Optional[str] = Field(None, max_length=60)
    industrial_decision: Optional[str] = Field(None, max_length=60)
    footer_text: Optional[str] = None
    footer_text_ar: Optional[str] = None
    show_customer: Optional[bool] = None
    show_due_date: Optional[bool] = None
    show_amount_due: Optional[bool] = None
    show_notes: Optional[bool] = None
    show_signature: Optional[bool] = None
    print_merchant_copy: Optional[bool] = None


class InvoiceTemplateRead(InvoiceTemplateFields):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    # None for the built-in fallback used before a company saves its own
    uuid: Optional[str] = None
    created_by_uuid: Optional[str] = None
    created_at: Optional[UtcDateTime] = None
    updated_at: Optional[UtcDateTime] = None
    printable_dots: int


class InvoiceTemplateListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(1, gt=0)
    per_page: int = Field(50, gt=0, le=100)


class InvoiceTemplatePage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_templates: List[InvoiceTemplateRead]
    total_count: int
    page: int
    per_page: int
    pages: int


class InvoiceReceiptParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # the company's default template when omitted
    template_uuid: Optional[str] = None
    # the template's language when omitted
    language: Optional[InvoiceLanguage] = None


class InvoiceReceiptLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_name: str
    quantity: float
    unit: UnitOfMeasure
    price_per_unit: float
    total_price: float


class InvoiceReceipt(BaseModel):
    """Everything a client needs to draw one printed invoice, already filtered by
    the template's show_* switches: a field the template hides is None here."""
    model_config = ConfigDict(extra="forbid")

    template: InvoiceTemplateRead
    language: InvoiceLanguage
    invoice_uuid: str
    invoice_number: int
    created_at: UtcDateTime
    currency: Currency
    customer_name: Optional[str] = None
    due_date: Optional[CalendarDay] = None
    notes: Optional[str] = None
    lines: List[InvoiceReceiptLine]
    total_amount: float
    # credit and debit notes applied; equals total_amount when there are none
    total_adjusted_amount: float
    amount_paid: Optional[float] = None
    amount_due: Optional[float] = None
