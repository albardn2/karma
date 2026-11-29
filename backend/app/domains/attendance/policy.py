"""A company's working hours, or the defaults until an admin sets them."""
from datetime import datetime, time

from app.domains.attendance.tenancy import require_account
from app.dto.attendance import AttendancePolicyBody, AttendancePolicyRead
from models.common import AttendancePolicy

FRIDAY = 4

DEFAULT_POLICY = AttendancePolicyRead(
    work_start=time(8, 0),
    work_end=time(16, 0),
    late_grace_minutes=10,
    weekend_days=[FRIDAY],
    is_custom=False,
)


def _read(row: AttendancePolicy) -> AttendancePolicyRead:
    return AttendancePolicyRead(
        work_start=row.work_start,
        work_end=row.work_end,
        late_grace_minutes=row.late_grace_minutes,
        weekend_days=list(row.weekend_days),
        is_custom=True,
    )


def load_policy(uow) -> AttendancePolicyRead:
    require_account(uow)
    row = uow.attendance_policy_repository.find_one()
    return _read(row) if row else DEFAULT_POLICY


def save_policy(uow, body: AttendancePolicyBody, user_uuid: str) -> AttendancePolicyRead:
    require_account(uow)
    row = uow.attendance_policy_repository.find_one() or AttendancePolicy()
    row.work_start = body.work_start
    row.work_end = body.work_end
    row.late_grace_minutes = body.late_grace_minutes
    row.weekend_days = list(body.weekend_days)
    row.updated_by_uuid = user_uuid
    row.updated_at = datetime.utcnow()
    uow.attendance_policy_repository.save(model=row, commit=True)
    return _read(row)
