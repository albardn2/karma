from app.adapters.repositories._abstract_repo import AbstractRepository
from models.common import AttendancePolicy


class AttendancePolicyRepository(AbstractRepository[AttendancePolicy]):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._type = AttendancePolicy
