"""In/out inference for a card scan: alternate within a business day, ignore double taps."""
from datetime import datetime, timedelta

import pytest

from app.domains.attendance.direction import DEBOUNCE, PreviousScan, decide_scan
from app.dto.attendance import AttendanceDirection

IN = AttendanceDirection.IN
OUT = AttendanceDirection.OUT
NOW = datetime(2026, 11, 29, 6, 0)


def test_first_scan_of_the_day_is_in():
    decision = decide_scan(None, NOW)
    assert (decision.direction, decision.duplicate) == (IN, False)


@pytest.mark.parametrize("previous, expected", [(IN, OUT), (OUT, IN)])
def test_a_later_scan_flips_the_previous_direction(previous, expected):
    decision = decide_scan(PreviousScan(NOW - DEBOUNCE, previous), NOW)
    assert (decision.direction, decision.duplicate) == (expected, False)


@pytest.mark.parametrize("previous", [IN, OUT])
def test_a_repeat_inside_the_debounce_window_is_a_duplicate_of_the_previous_scan(previous):
    decision = decide_scan(PreviousScan(NOW - DEBOUNCE + timedelta(seconds=1), previous), NOW)
    assert (decision.direction, decision.duplicate) == (previous, True)
