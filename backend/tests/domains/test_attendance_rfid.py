"""Card codes typed by a USB RFID reader, and one card per live employee per company."""
from types import SimpleNamespace

import pytest

from app.domains.attendance.cards import ensure_card_free
from app.domains.attendance.rfid import RFID_CODE_MAX_LENGTH, normalize_rfid_code
from app.dto.employee import EmployeeCreate, EmployeeUpdate
from app.entrypoint.routes.common.errors import BadRequestError

CODE = "0004521877"


@pytest.mark.parametrize("raw", [CODE, f"  {CODE}\r\n", f"\t{CODE} "])
def test_surrounding_whitespace_from_the_reader_is_stripped(raw):
    assert normalize_rfid_code(raw) == CODE


@pytest.mark.parametrize("raw", [None, "", "   ", "\r\n"])
def test_blank_means_no_card(raw):
    assert normalize_rfid_code(raw) is None


@pytest.mark.parametrize("raw", ["12\x0034", "A" * (RFID_CODE_MAX_LENGTH + 1)])
def test_unprintable_or_overlong_input_is_rejected(raw):
    with pytest.raises(ValueError):
        normalize_rfid_code(raw)


def test_employee_create_stores_the_normalized_code():
    payload = EmployeeCreate(full_name="Rami", phone_number="0999", rfid_code=f" {CODE}\n")
    assert payload.rfid_code == CODE


def test_employee_update_with_explicit_null_clears_the_card():
    payload = EmployeeUpdate(rfid_code=None)
    assert payload.model_dump(exclude_unset=True) == {"rfid_code": None}


class _EmployeeRepo:
    def __init__(self, holders):
        self.holders = holders
        self.queried_with = None

    def find_all(self, **kwargs):
        self.queried_with = kwargs
        return self.holders


def _uow(holders):
    return SimpleNamespace(employee_repository=_EmployeeRepo(holders))


def test_a_card_held_by_another_live_employee_is_refused():
    uow = _uow([SimpleNamespace(uuid="other")])
    with pytest.raises(BadRequestError):
        ensure_card_free(uow, CODE, employee_uuid="me")
    assert uow.employee_repository.queried_with == {"rfid_code": CODE, "is_deleted": False}


def test_an_employee_keeping_their_own_card_is_allowed():
    ensure_card_free(_uow([SimpleNamespace(uuid="me")]), CODE, employee_uuid="me")


def test_no_card_needs_no_check():
    uow = _uow([SimpleNamespace(uuid="other")])
    ensure_card_free(uow, None, employee_uuid="me")
    assert uow.employee_repository.queried_with is None
