"""Attendance per employee per day, week or month.

One query fetches the plain scan rows for the range; everything else is a pure
fold over them, so the rules below are unit-tested without a database.

Rules:
- A day's scans pair up IN -> OUT. Only closed pairs count as time present; an
  IN left open at the end of the day marks the day "missing out".
- Late: the day's first IN is past work start plus the grace period, on a workday.
  Late minutes are counted from work start.
- Absent: a workday with no scan, from the employee's first day on the books.
  Today is not judged until it has a scan, and future days are never judged.
- Weeks start on Saturday, the first workday after the Friday weekend.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy import or_

from billing_cycle import DAMASCUS_OFFSET_HOURS, damascus_date
from app.domains.attendance.policy import load_policy
from app.domains.attendance.tenancy import require_account
from app.dto.attendance import (
    AnalyticsParams,
    AnalyticsRead,
    AttendanceDirection,
    AttendanceFigures,
    AttendanceGroupBy,
    AttendancePolicyRead,
    EmployeePeriodRead,
    PeriodRead,
)
from models.common import AttendanceEvent, Employee

SATURDAY = 5


@dataclass(frozen=True)
class ScanRow:
    employee_uuid: str
    business_day: date
    scanned_at: datetime
    direction: AttendanceDirection


@dataclass(frozen=True)
class DayRecord:
    first_in: Optional[datetime]
    last_out: Optional[datetime]
    worked_seconds: int
    missing_out: bool


@dataclass(frozen=True)
class EmployeeInfo:
    uuid: str
    full_name: str
    # first Damascus day the employee could be expected at work
    active_from: date


def _fold_one_day(scans: list[ScanRow]) -> DayRecord:
    first_in = last_out = opened = None
    worked = 0
    for scan in scans:
        if scan.direction == AttendanceDirection.IN:
            first_in = first_in or scan.scanned_at
            opened = opened or scan.scanned_at
            continue
        last_out = scan.scanned_at
        if opened is not None:
            worked += int((scan.scanned_at - opened).total_seconds())
            opened = None
    return DayRecord(first_in, last_out, worked, missing_out=opened is not None)


def fold_days(rows: Iterable[ScanRow]) -> dict[tuple[str, date], DayRecord]:
    """One record per employee and day; `rows` in any order."""
    grouped: dict[tuple[str, date], list[ScanRow]] = defaultdict(list)
    for row in rows:
        grouped[(row.employee_uuid, row.business_day)].append(row)
    return {
        key: _fold_one_day(sorted(scans, key=lambda s: s.scanned_at))
        for key, scans in grouped.items()
    }


def damascus_minute(utc: datetime) -> int:
    """Wall-clock minutes since Damascus midnight of a naive UTC timestamp."""
    local = utc + timedelta(hours=DAMASCUS_OFFSET_HOURS)
    return local.hour * 60 + local.minute


def is_workday(day: date, policy: AttendancePolicyRead) -> bool:
    return day.weekday() not in policy.weekend_days


def late_minutes(first_in: datetime, policy: AttendancePolicyRead) -> int:
    """Minutes past work start, or 0 when within the grace period."""
    start = policy.work_start.hour * 60 + policy.work_start.minute
    late = damascus_minute(first_in) - start
    return late if late > policy.late_grace_minutes else 0


def period_bounds(start: date, end: date, group_by: AttendanceGroupBy) -> list[tuple[date, date]]:
    """Inclusive [first, last] day of each period, clipped to [start, end]."""
    periods = []
    day = start
    while day <= end:
        if group_by == AttendanceGroupBy.DAY:
            last = day
        elif group_by == AttendanceGroupBy.WEEK:
            last = day + timedelta(days=(SATURDAY - 1 - day.weekday()) % 7)
        else:
            next_month = date(day.year + day.month // 12, day.month % 12 + 1, 1)
            last = next_month - timedelta(days=1)
        last = min(last, end)
        periods.append((day, last))
        day = last + timedelta(days=1)
    return periods


@dataclass
class _Tally:
    workdays: int = 0
    days_present: int = 0
    days_absent: int = 0
    days_late: int = 0
    late_minutes: int = 0
    missing_out_days: int = 0
    worked_seconds: int = 0
    first_in_minutes: list[int] = field(default_factory=list)

    def add(self, other: "_Tally") -> None:
        self.workdays += other.workdays
        self.days_present += other.days_present
        self.days_absent += other.days_absent
        self.days_late += other.days_late
        self.late_minutes += other.late_minutes
        self.missing_out_days += other.missing_out_days
        self.worked_seconds += other.worked_seconds
        self.first_in_minutes.extend(other.first_in_minutes)

    def figures(self) -> dict:
        minutes = self.first_in_minutes
        return dict(
            workdays=self.workdays,
            days_present=self.days_present,
            days_absent=self.days_absent,
            days_late=self.days_late,
            late_minutes=self.late_minutes,
            missing_out_days=self.missing_out_days,
            worked_minutes=self.worked_seconds // 60,
            avg_first_in_minute=round(sum(minutes) / len(minutes)) if minutes else None,
        )


def _tally_day(record: Optional[DayRecord], day: date, employee: EmployeeInfo,
               policy: AttendancePolicyRead, today: date) -> _Tally:
    tally = _Tally()
    if day > today:
        return tally
    workday = is_workday(day, policy)
    if record is None:
        # today without a scan is not judged yet
        if workday and employee.active_from <= day < today:
            tally.workdays = 1
            tally.days_absent = 1
        return tally
    tally.workdays = int(workday)
    tally.days_present = 1
    tally.worked_seconds = record.worked_seconds
    tally.missing_out_days = int(record.missing_out)
    if record.first_in is not None:
        tally.first_in_minutes.append(damascus_minute(record.first_in))
        if workday:
            late = late_minutes(record.first_in, policy)
            tally.days_late = int(late > 0)
            tally.late_minutes = late
    return tally


def summarize(days: dict[tuple[str, date], DayRecord], employees: list[EmployeeInfo],
              start: date, end: date, group_by: AttendanceGroupBy,
              policy: AttendancePolicyRead, today: date) -> list[PeriodRead]:
    periods = []
    for first, last in period_bounds(start, end, group_by):
        span = [first + timedelta(days=i) for i in range((last - first).days + 1)]
        rows = []
        totals = _Tally()
        for employee in employees:
            tally = _Tally()
            for day in span:
                tally.add(_tally_day(days.get((employee.uuid, day)), day, employee, policy, today))
            totals.add(tally)
            single = days.get((employee.uuid, first)) if first == last else None
            rows.append(EmployeePeriodRead(
                employee_uuid=employee.uuid,
                full_name=employee.full_name,
                first_in=single.first_in if single else None,
                last_out=single.last_out if single else None,
                **tally.figures(),
            ))
        periods.append(PeriodRead(start=first, end=last, rows=rows,
                                  totals=AttendanceFigures(**totals.figures())))
    return periods


def fetch_scan_rows(session, account_uuid: str, start: date, end: date,
                    employee_uuid: Optional[str]) -> list[ScanRow]:
    query = session.query(
        AttendanceEvent.employee_uuid,
        AttendanceEvent.business_day,
        AttendanceEvent.scanned_at,
        AttendanceEvent.direction,
    ).filter(
        AttendanceEvent.account_uuid == account_uuid,
        AttendanceEvent.business_day >= start,
        AttendanceEvent.business_day <= end,
        AttendanceEvent.voided_at.is_(None),
    )
    if employee_uuid:
        query = query.filter(AttendanceEvent.employee_uuid == employee_uuid)
    return [
        ScanRow(r.employee_uuid, r.business_day, r.scanned_at, AttendanceDirection(r.direction))
        for r in query.all()
    ]


def fetch_employees(session, account_uuid: str, employee_uuid: Optional[str],
                    scanned_uuids: set[str]) -> list[EmployeeInfo]:
    """Live employees, plus deleted ones who still have scans in the range."""
    live_or_scanned = Employee.is_deleted.is_(False)
    if scanned_uuids:
        live_or_scanned = or_(live_or_scanned, Employee.uuid.in_(scanned_uuids))
    query = session.query(Employee.uuid, Employee.full_name, Employee.created_at).filter(
        Employee.account_uuid == account_uuid, live_or_scanned)
    if employee_uuid:
        query = query.filter(Employee.uuid == employee_uuid)
    return [
        EmployeeInfo(r.uuid, r.full_name, damascus_date(r.created_at))
        for r in query.order_by(Employee.full_name).all()
    ]


def attendance_analytics(uow, params: AnalyticsParams, now: datetime) -> AnalyticsRead:
    """`now` is naive UTC."""
    account_uuid = require_account(uow)
    policy = load_policy(uow)
    rows = fetch_scan_rows(uow.session, account_uuid, params.start, params.end, params.employee_uuid)
    employees = fetch_employees(uow.session, account_uuid, params.employee_uuid,
                                {r.employee_uuid for r in rows})
    periods = summarize(fold_days(rows), employees, params.start, params.end,
                        params.group_by, policy, damascus_date(now))
    return AnalyticsRead(start=params.start, end=params.end, group_by=params.group_by,
                         policy=policy, periods=periods)
