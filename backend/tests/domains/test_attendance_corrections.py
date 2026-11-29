"""Admin corrections: manual entries in Damascus time, and voiding without deleting."""
from datetime import date, datetime, time
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.domains.attendance.corrections import ensure_not_future, ensure_voidable, manual_scanned_at
from app.dto.attendance import ManualEntryCreate, VoidRequest
from app.entrypoint.routes.common.errors import BadRequestError

DAY = date(2026, 11, 29)
NOW = datetime(2026, 11, 29, 12, 0)


@pytest.mark.parametrize("local, expected_utc", [
    (time(8, 0), datetime(2026, 11, 29, 5, 0)),
    (time(16, 5), datetime(2026, 11, 29, 13, 5)),
    # before 03:00 in Damascus is still the previous day in UTC
    (time(1, 30), datetime(2026, 11, 28, 22, 30)),
])
def test_a_manual_entry_time_is_damascus_wall_clock(local, expected_utc):
    assert manual_scanned_at(DAY, local) == expected_utc


def test_an_entry_in_the_future_is_refused():
    with pytest.raises(BadRequestError):
        ensure_not_future(datetime(2026, 11, 29, 12, 1), NOW)


def test_an_entry_up_to_now_is_allowed():
    ensure_not_future(NOW, NOW)


def test_an_entry_already_voided_cannot_be_voided_again():
    with pytest.raises(BadRequestError):
        ensure_voidable(SimpleNamespace(voided_at=NOW))


def test_a_live_entry_can_be_voided():
    ensure_voidable(SimpleNamespace(voided_at=None))


def test_a_manual_entry_needs_a_note():
    with pytest.raises(ValidationError):
        ManualEntryCreate(employee_uuid="e", day=DAY, time=time(16), direction="out", note="")


def test_voiding_needs_a_reason():
    with pytest.raises(ValidationError):
        VoidRequest(reason="")
