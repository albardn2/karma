"""Whether a card scan is an arrival or a departure.

Within one Damascus business day an employee's scans alternate, starting with
IN. A repeat of the same card inside DEBOUNCE is a double tap on the reader and
does not flip the state.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from app.dto.attendance import AttendanceDirection

DEBOUNCE = timedelta(seconds=60)


@dataclass(frozen=True)
class PreviousScan:
    scanned_at: datetime
    direction: AttendanceDirection


@dataclass(frozen=True)
class ScanDecision:
    direction: AttendanceDirection
    duplicate: bool


def decide_scan(previous_today: Optional[PreviousScan], now: datetime) -> ScanDecision:
    """`previous_today` is the employee's latest scan on the same business day."""
    if previous_today is None:
        return ScanDecision(AttendanceDirection.IN, duplicate=False)
    if now - previous_today.scanned_at < DEBOUNCE:
        return ScanDecision(previous_today.direction, duplicate=True)
    if previous_today.direction == AttendanceDirection.IN:
        return ScanDecision(AttendanceDirection.OUT, duplicate=False)
    return ScanDecision(AttendanceDirection.IN, duplicate=False)
