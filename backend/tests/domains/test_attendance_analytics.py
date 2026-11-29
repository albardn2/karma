"""Attendance analytics: pairing scans into time present, lateness, absence and periods.

Times below are naive UTC; Damascus is UTC+3, so 05:00 UTC is 08:00 at work.
Default policy: work starts 08:00, 10 minutes grace, Friday off.
"""
from datetime import date, datetime

import pytest

from app.domains.attendance.analytics import (
    DayRecord,
    EmployeeInfo,
    ScanRow,
    fold_days,
    late_minutes,
    period_bounds,
    summarize,
)
from app.domains.attendance.policy import DEFAULT_POLICY
from app.dto.attendance import AttendanceDirection, AttendanceGroupBy

IN = AttendanceDirection.IN
OUT = AttendanceDirection.OUT
EMP = "emp-1"
SAT = date(2026, 11, 21)
SUN = date(2026, 11, 22)
FRI = date(2026, 11, 27)
HIRED_LONG_AGO = date(2020, 1, 1)


def scan(day: date, hour: int, minute: int, direction: AttendanceDirection) -> ScanRow:
    return ScanRow(EMP, day, datetime(day.year, day.month, day.day, hour, minute), direction)


def employee(active_from: date = HIRED_LONG_AGO) -> EmployeeInfo:
    return EmployeeInfo(EMP, "Rami", active_from)


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute)


# --- pairing --------------------------------------------------------------


def test_closed_pairs_add_up_to_time_present():
    rows = [scan(SAT, 5, 0, IN), scan(SAT, 9, 0, OUT), scan(SAT, 10, 0, IN), scan(SAT, 13, 30, OUT)]
    record = fold_days(rows)[(EMP, SAT)]
    assert record == DayRecord(at(SAT, 5), at(SAT, 13, 30), worked_seconds=(4 + 3.5) * 3600,
                               missing_out=False)


def test_an_in_left_open_marks_the_day_missing_out_and_adds_no_time():
    rows = [scan(SAT, 5, 0, IN), scan(SAT, 9, 0, OUT), scan(SAT, 10, 0, IN)]
    record = fold_days(rows)[(EMP, SAT)]
    assert (record.worked_seconds, record.missing_out) == (4 * 3600, True)


def test_rows_are_paired_in_time_order_whatever_order_they_arrive_in():
    rows = [scan(SAT, 13, 0, OUT), scan(SAT, 5, 0, IN)]
    assert fold_days(rows)[(EMP, SAT)].worked_seconds == 8 * 3600


def test_an_out_with_no_open_in_counts_as_the_last_out_but_adds_no_time():
    record = fold_days([scan(SAT, 13, 0, OUT)])[(EMP, SAT)]
    assert (record.first_in, record.last_out, record.worked_seconds) == (None, at(SAT, 13), 0)


def test_days_are_kept_apart():
    days = fold_days([scan(SAT, 5, 0, IN), scan(SUN, 5, 0, IN)])
    assert set(days) == {(EMP, SAT), (EMP, SUN)}


# --- lateness -------------------------------------------------------------


@pytest.mark.parametrize("utc_hour, utc_minute, expected", [
    (4, 55, 0),    # 07:55, early
    (5, 10, 0),    # 08:10, the last minute of grace
    (5, 11, 11),   # 08:11, late, counted from work start
    (6, 30, 90),   # 09:30
])
def test_late_minutes_count_from_work_start_once_past_the_grace(utc_hour, utc_minute, expected):
    assert late_minutes(at(SAT, utc_hour, utc_minute), DEFAULT_POLICY) == expected


# --- periods --------------------------------------------------------------


def test_weeks_run_saturday_to_friday_and_are_clipped_to_the_range():
    assert period_bounds(date(2026, 11, 19), date(2026, 12, 1), AttendanceGroupBy.WEEK) == [
        (date(2026, 11, 19), date(2026, 11, 20)),
        (date(2026, 11, 21), date(2026, 11, 27)),
        (date(2026, 11, 28), date(2026, 12, 1)),
    ]


def test_months_are_calendar_months_including_december():
    assert period_bounds(date(2026, 11, 15), date(2027, 1, 3), AttendanceGroupBy.MONTH) == [
        (date(2026, 11, 15), date(2026, 11, 30)),
        (date(2026, 12, 1), date(2026, 12, 31)),
        (date(2027, 1, 1), date(2027, 1, 3)),
    ]


def test_days_are_one_period_each():
    assert period_bounds(SAT, SUN, AttendanceGroupBy.DAY) == [(SAT, SAT), (SUN, SUN)]


# --- summary --------------------------------------------------------------


def summarize_week(rows, today, active_from=HIRED_LONG_AGO):
    periods = summarize(fold_days(rows), [employee(active_from)], SAT, FRI,
                        AttendanceGroupBy.WEEK, DEFAULT_POLICY, today)
    assert len(periods) == 1
    return periods[0]


def test_a_workday_without_a_scan_is_absent_and_friday_is_not():
    period = summarize_week([], today=date(2026, 12, 1))
    row = period.rows[0]
    assert (row.workdays, row.days_absent, row.days_present) == (6, 6, 0)


def test_today_without_a_scan_is_not_judged_yet_and_future_days_never_are():
    # Monday: Saturday and Sunday are past, Monday is today, the rest is future
    row = summarize_week([], today=date(2026, 11, 23)).rows[0]
    assert (row.workdays, row.days_absent) == (2, 2)


def test_days_before_the_employee_was_added_are_not_absences():
    row = summarize_week([], today=date(2026, 12, 1), active_from=date(2026, 11, 25)).rows[0]
    assert (row.workdays, row.days_absent) == (2, 2)


def test_a_late_present_day_counts_as_present_and_late():
    rows = [scan(SAT, 6, 0, IN), scan(SAT, 13, 0, OUT)]  # 09:00 to 16:00
    row = summarize_week(rows, today=SAT).rows[0]
    assert (row.workdays, row.days_present, row.days_absent) == (1, 1, 0)
    assert (row.days_late, row.late_minutes, row.worked_minutes) == (1, 60, 7 * 60)
    assert row.avg_first_in_minute == 9 * 60


def test_coming_in_on_the_weekend_is_presence_but_never_late():
    rows = [scan(FRI, 9, 0, IN), scan(FRI, 11, 0, OUT)]
    row = summarize(fold_days(rows), [employee()], FRI, FRI, AttendanceGroupBy.DAY,
                    DEFAULT_POLICY, FRI)[0].rows[0]
    assert (row.workdays, row.days_present, row.days_late) == (0, 1, 0)


def test_a_single_day_period_carries_first_in_and_last_out():
    rows = [scan(SAT, 5, 0, IN), scan(SAT, 13, 0, OUT)]
    row = summarize(fold_days(rows), [employee()], SAT, SAT, AttendanceGroupBy.DAY,
                    DEFAULT_POLICY, SAT)[0].rows[0]
    assert (row.first_in, row.last_out) == (at(SAT, 5), at(SAT, 13))


def test_company_totals_add_up_employee_days():
    other = EmployeeInfo("emp-2", "Lina", HIRED_LONG_AGO)
    rows = [scan(SAT, 5, 0, IN), scan(SAT, 13, 0, OUT)]
    period = summarize(fold_days(rows), [employee(), other], SAT, SAT, AttendanceGroupBy.DAY,
                       DEFAULT_POLICY, SUN)[0]
    totals = period.totals
    assert (totals.workdays, totals.days_present, totals.days_absent) == (2, 1, 1)
    assert totals.worked_minutes == 8 * 60
