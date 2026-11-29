"""Admin corrections: adding a manual entry and voiding a wrong one.

A voided entry is never deleted or edited; it keeps its facts and records who
voided it, when and why, and stops counting anywhere attendance is computed.
"""
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import aliased

from billing_cycle import day_start_utc
from app.domains.attendance.tenancy import require_account
from app.dto.attendance import (
    AttendanceDirection,
    AttendanceSource,
    EntryListParams,
    EntryRead,
    ManualEntryCreate,
)
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError
from models.common import AttendanceEvent, Employee, User


def manual_scanned_at(day: date, local_time: time) -> datetime:
    """Naive UTC of a Damascus wall-clock time on a Damascus business day."""
    return day_start_utc(day) + timedelta(hours=local_time.hour, minutes=local_time.minute)


def ensure_not_future(scanned_at: datetime, now: datetime) -> None:
    if scanned_at > now:
        raise BadRequestError("An entry cannot be in the future")


def ensure_voidable(event) -> None:
    if event.voided_at is not None:
        raise BadRequestError("This entry is already voided")


def _lock_live_employee(session, account_uuid: str, employee_uuid: str) -> Employee:
    # same lock as a kiosk scan, so a manual entry and a scan cannot interleave
    employee = (
        session.query(Employee)
        .filter(
            Employee.account_uuid == account_uuid,
            Employee.uuid == employee_uuid,
            Employee.is_deleted.is_(False),
        )
        .with_for_update()
        .one_or_none()
    )
    if employee is None:
        raise NotFoundError("Employee not found")
    return employee


def add_manual_entry(uow, body: ManualEntryCreate, user_uuid: str, now: datetime) -> EntryRead:
    """`now` is naive UTC."""
    account_uuid = require_account(uow)
    scanned_at = manual_scanned_at(body.day, body.time)
    ensure_not_future(scanned_at, now)
    employee = _lock_live_employee(uow.session, account_uuid, body.employee_uuid)
    event = AttendanceEvent(
        employee_uuid=employee.uuid,
        scanned_at=scanned_at,
        business_day=body.day,
        direction=body.direction.value,
        source=AttendanceSource.MANUAL.value,
        note=body.note.strip(),
        recorded_by_uuid=user_uuid,
        created_at=now,
    )
    uow.attendance_event_repository.save(model=event, commit=True)
    return _read_one(uow.session, account_uuid, event.uuid)


def void_entry(uow, event_uuid: str, reason: str, user_uuid: str, now: datetime) -> EntryRead:
    """`now` is naive UTC."""
    account_uuid = require_account(uow)
    event = uow.attendance_event_repository.find_one(uuid=event_uuid)
    if event is None:
        raise NotFoundError("Entry not found")
    ensure_voidable(event)
    event.voided_at = now
    event.voided_by_uuid = user_uuid
    event.void_reason = reason.strip()
    uow.attendance_event_repository.save(model=event, commit=True)
    return _read_one(uow.session, account_uuid, event.uuid)


def _entries_query(session, account_uuid: str):
    recorder = aliased(User)
    voider = aliased(User)
    return (
        session.query(
            AttendanceEvent.uuid,
            AttendanceEvent.employee_uuid,
            AttendanceEvent.scanned_at,
            AttendanceEvent.business_day,
            AttendanceEvent.direction,
            AttendanceEvent.source,
            AttendanceEvent.note,
            recorder.username.label("recorded_by"),
            AttendanceEvent.voided_at,
            voider.username.label("voided_by"),
            AttendanceEvent.void_reason,
        )
        .outerjoin(recorder, recorder.uuid == AttendanceEvent.recorded_by_uuid)
        .outerjoin(voider, voider.uuid == AttendanceEvent.voided_by_uuid)
        .filter(AttendanceEvent.account_uuid == account_uuid)
    )


def _to_read(row) -> EntryRead:
    return EntryRead(
        uuid=row.uuid,
        employee_uuid=row.employee_uuid,
        scanned_at=row.scanned_at,
        business_day=row.business_day,
        direction=AttendanceDirection(row.direction),
        source=AttendanceSource(row.source),
        note=row.note,
        recorded_by=row.recorded_by,
        voided_at=row.voided_at,
        voided_by=row.voided_by,
        void_reason=row.void_reason,
    )


def _read_one(session, account_uuid: str, event_uuid: str) -> EntryRead:
    row = _entries_query(session, account_uuid).filter(AttendanceEvent.uuid == event_uuid).one()
    return _to_read(row)


def list_entries(uow, params: EntryListParams) -> list[EntryRead]:
    """One employee's entries over a range, voided ones included, oldest first."""
    account_uuid = require_account(uow)
    rows = (
        _entries_query(uow.session, account_uuid)
        .filter(
            AttendanceEvent.employee_uuid == params.employee_uuid,
            AttendanceEvent.business_day >= params.start,
            AttendanceEvent.business_day <= params.end,
        )
        .order_by(AttendanceEvent.scanned_at)
        .all()
    )
    return [_to_read(r) for r in rows]
