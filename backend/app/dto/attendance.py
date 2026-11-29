from datetime import date, time
from enum import Enum
from typing import List, Optional

import pydantic
from pydantic import BaseModel, ConfigDict, Field

from app.dto.utc_datetime import UtcDateTime

# Longest range one analytics request may cover; a year and a bit, so a full
# calendar year grouped by month always fits.
MAX_ANALYTICS_DAYS = 400


class AttendanceDirection(str, Enum):
    IN = "in"
    OUT = "out"


class AttendanceSource(str, Enum):
    KIOSK = "kiosk"
    MANUAL = "manual"


class AttendanceGroupBy(str, Enum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"


class ScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=256)


class KioskEventRead(BaseModel):
    """A scan as the kiosk shows it: no card code, since anyone standing at the
    kiosk can read the screen."""
    model_config = ConfigDict(extra="forbid")
    uuid: str
    employee_uuid: str
    employee_name: str
    direction: AttendanceDirection
    scanned_at: UtcDateTime


class ScanResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: KioskEventRead
    # True when the scan repeated the previous one within the debounce window,
    # so no new row was written and `event` is the earlier scan
    duplicate: bool


class KioskToday(BaseModel):
    model_config = ConfigDict(extra="forbid")
    business_day: date
    events: List[KioskEventRead]


# Longest range the corrections list may cover for one employee.
MAX_ENTRY_LIST_DAYS = 62
NOTE_MAX_LENGTH = 500


class ManualEntryCreate(BaseModel):
    """An entry an admin adds by hand, e.g. a check-out the employee forgot to scan.
    `day` and `time` are the Damascus calendar day and wall-clock time."""
    model_config = ConfigDict(extra="forbid")
    employee_uuid: str
    day: date
    time: time
    direction: AttendanceDirection
    note: str = Field(min_length=1, max_length=NOTE_MAX_LENGTH)


class VoidRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=NOTE_MAX_LENGTH)


class EntryListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_uuid: str
    start: date
    end: date

    @pydantic.model_validator(mode="after")
    def valid_range(cls, values):
        if values.end < values.start:
            raise ValueError("end must not be before start")
        if (values.end - values.start).days + 1 > MAX_ENTRY_LIST_DAYS:
            raise ValueError(f"the range may cover at most {MAX_ENTRY_LIST_DAYS} days")
        return values


class EntryRead(BaseModel):
    """An entry as an admin reviews it: voided ones included, with who did what."""
    model_config = ConfigDict(extra="forbid")
    uuid: str
    employee_uuid: str
    scanned_at: UtcDateTime
    business_day: date
    direction: AttendanceDirection
    source: AttendanceSource
    note: Optional[str]
    recorded_by: Optional[str]
    voided_at: Optional[UtcDateTime]
    voided_by: Optional[str]
    void_reason: Optional[str]


class AttendancePolicyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    work_start: time
    work_end: time
    late_grace_minutes: int = Field(ge=0, le=240)
    # Python weekday numbers, Monday = 0 ... Sunday = 6
    weekend_days: List[int]

    @pydantic.field_validator("weekend_days")
    def valid_weekdays(cls, v: List[int]) -> List[int]:
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("weekend_days must be weekday numbers 0 (Monday) to 6 (Sunday)")
        if len(set(v)) == 7:
            raise ValueError("at least one day of the week must be a workday")
        return sorted(set(v))

    @pydantic.model_validator(mode="after")
    def start_before_end(cls, values):
        if values.work_start >= values.work_end:
            raise ValueError("work_start must be before work_end")
        return values


class AttendancePolicyRead(AttendancePolicyBody):
    # False while the company still runs on the built-in defaults
    is_custom: bool


class AnalyticsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: date
    end: date
    group_by: AttendanceGroupBy = AttendanceGroupBy.DAY
    employee_uuid: Optional[str] = None

    @pydantic.model_validator(mode="after")
    def valid_range(cls, values):
        if values.end < values.start:
            raise ValueError("end must not be before start")
        if (values.end - values.start).days + 1 > MAX_ANALYTICS_DAYS:
            raise ValueError(f"the range may cover at most {MAX_ANALYTICS_DAYS} days")
        return values


class AttendanceFigures(BaseModel):
    """Counts over a period. A day counts once per employee, so company totals
    are employee-days."""
    model_config = ConfigDict(extra="forbid")
    workdays: int
    days_present: int
    days_absent: int
    days_late: int
    late_minutes: int
    missing_out_days: int
    worked_minutes: int
    # Damascus wall-clock minutes since midnight, averaged over present days
    avg_first_in_minute: Optional[int]


class EmployeePeriodRead(AttendanceFigures):
    employee_uuid: str
    full_name: str
    # only filled for single-day periods
    first_in: Optional[UtcDateTime] = None
    last_out: Optional[UtcDateTime] = None


class PeriodRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: date
    end: date
    rows: List[EmployeePeriodRead]
    totals: AttendanceFigures


class AnalyticsRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: date
    end: date
    group_by: AttendanceGroupBy
    policy: AttendancePolicyRead
    periods: List[PeriodRead]
