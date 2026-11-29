"""Recording a card scan at the kiosk, and the kiosk's list of today's scans."""
from dataclasses import dataclass
from datetime import datetime

from billing_cycle import damascus_date
from app.domains.attendance.direction import PreviousScan, decide_scan
from app.domains.attendance.rfid import normalize_rfid_code
from app.domains.attendance.tenancy import require_account
from app.dto.attendance import (
    AttendanceDirection,
    AttendanceSource,
    KioskEventRead,
    KioskToday,
    ScanResult,
)
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError
from models.common import AttendanceEvent, Employee

# A day's scans for a facility fit comfortably; the cap only bounds a runaway.
TODAY_LIMIT = 1000


def _kiosk_event(event: AttendanceEvent, employee_name: str) -> KioskEventRead:
    return KioskEventRead(
        uuid=event.uuid,
        employee_uuid=event.employee_uuid,
        employee_name=employee_name,
        direction=AttendanceDirection(event.direction),
        scanned_at=event.scanned_at,
    )


def _lock_employee_by_card(session, account_uuid: str, code: str) -> Employee:
    # FOR UPDATE serialises two scans of the same card, so both cannot read the
    # same "previous scan" and record the same direction twice.
    employee = (
        session.query(Employee)
        .filter(
            Employee.account_uuid == account_uuid,
            Employee.rfid_code == code,
            Employee.is_deleted.is_(False),
        )
        .with_for_update()
        .one_or_none()
    )
    if employee is None:
        raise NotFoundError("Card not recognized")
    return employee


def _latest_scan_on(session, account_uuid: str, employee_uuid: str, day) -> AttendanceEvent | None:
    return (
        session.query(AttendanceEvent)
        .filter(
            AttendanceEvent.account_uuid == account_uuid,
            AttendanceEvent.employee_uuid == employee_uuid,
            AttendanceEvent.business_day == day,
            AttendanceEvent.voided_at.is_(None),
        )
        .order_by(AttendanceEvent.scanned_at.desc())
        .first()
    )


def record_scan(uow, raw_code: str, recorded_by_uuid: str, now: datetime) -> ScanResult:
    """`now` is naive UTC."""
    account_uuid = require_account(uow)
    try:
        code = normalize_rfid_code(raw_code)
    except ValueError as exc:
        raise BadRequestError(str(exc))
    if code is None:
        raise BadRequestError("Empty card code")

    employee = _lock_employee_by_card(uow.session, account_uuid, code)
    day = damascus_date(now)
    latest = _latest_scan_on(uow.session, account_uuid, employee.uuid, day)
    previous = (
        PreviousScan(latest.scanned_at, AttendanceDirection(latest.direction)) if latest else None
    )
    decision = decide_scan(previous, now)
    if decision.duplicate:
        result = ScanResult(event=_kiosk_event(latest, employee.full_name), duplicate=True)
        uow.session.rollback()  # release the row lock
        return result

    event = AttendanceEvent(
        employee_uuid=employee.uuid,
        scanned_at=now,
        business_day=day,
        direction=decision.direction.value,
        source=AttendanceSource.KIOSK.value,
        rfid_code=code,
        recorded_by_uuid=recorded_by_uuid,
        created_at=now,
    )
    uow.attendance_event_repository.save(model=event, commit=True)
    return ScanResult(event=_kiosk_event(event, employee.full_name), duplicate=False)


def scans_today(uow, now: datetime) -> KioskToday:
    """Every scan of the current Damascus day, newest first."""
    account_uuid = require_account(uow)
    day = damascus_date(now)
    rows = (
        uow.session.query(
            AttendanceEvent.uuid,
            AttendanceEvent.employee_uuid,
            AttendanceEvent.direction,
            AttendanceEvent.scanned_at,
            Employee.full_name,
        )
        .join(Employee, Employee.uuid == AttendanceEvent.employee_uuid)
        .filter(
            AttendanceEvent.account_uuid == account_uuid,
            AttendanceEvent.business_day == day,
            AttendanceEvent.voided_at.is_(None),
        )
        .order_by(AttendanceEvent.scanned_at.desc())
        .limit(TODAY_LIMIT)
        .all()
    )
    return KioskToday(
        business_day=day,
        events=[
            KioskEventRead(
                uuid=r.uuid,
                employee_uuid=r.employee_uuid,
                employee_name=r.full_name,
                direction=AttendanceDirection(r.direction),
                scanned_at=r.scanned_at,
            )
            for r in rows
        ],
    )
