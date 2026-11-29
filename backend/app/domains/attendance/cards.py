"""Keeping each attendance card on at most one live employee per company."""
from typing import Optional

from app.entrypoint.routes.common.errors import BadRequestError


def ensure_card_free(uow, code: Optional[str], employee_uuid: Optional[str]) -> None:
    """Reject `code` if another live employee of the caller's company holds it.

    The partial unique index enforces the same rule; checking first turns the
    common case into a readable error instead of an IntegrityError.
    """
    if code is None:
        return
    holders = uow.employee_repository.find_all(rfid_code=code, is_deleted=False)
    if any(e.uuid != employee_uuid for e in holders):
        raise BadRequestError("This card is already assigned to another employee")
