"""Who may use the attendance kiosk and who may see attendance analytics.

Two gates decide it: the chokepoint's endpoint_allowed on (blueprint, method)
against the caller's preset, then scopes_required, which keeps an admin-only
route closed to every non-admin whatever their preset grants. The kiosk must
pass both for the HR role; analytics must fail the second for everyone but admins.
"""
from datetime import date, time

import pytest
from flask import Flask, g
from flask_jwt_extended import JWTManager, create_access_token

from app.domains.attendance.tenancy import require_account
from app.dto.attendance import (
    AnalyticsRead,
    AttendanceGroupBy,
    AttendancePolicyRead,
    KioskToday,
)
from app.entrypoint.routes.attendance import routes as attendance_routes
from app.entrypoint.routes.common import permissions as perms
from app.entrypoint.routes.common.errors import BadRequestError, register_error_handlers

HR = "hr"
ADMIN = "admin"
POLICY = AttendancePolicyRead(work_start=time(8), work_end=time(16), late_grace_minutes=10,
                              weekend_days=[4], is_custom=False)
TODAY = date(2026, 11, 29)


@pytest.fixture
def hr_preset():
    return perms.ROLE_PRESETS_BASELINE[HR]


def test_hr_preset_grants_recording_and_reading_scans_only(hr_preset):
    assert hr_preset == {"modules": ["hr"], "endpoints": {"attendance": ["create", "read"]}}


@pytest.mark.parametrize("blueprint, method", [
    ("attendance", "PUT"), ("attendance", "DELETE"),
    ("employee", "GET"), ("customer", "GET"), ("payment", "POST"),
])
def test_hr_preset_denies_everything_else(hr_preset, blueprint, method):
    assert not perms.endpoint_allowed(hr_preset, blueprint, method)


@pytest.mark.parametrize("role", sorted(set(perms.ROLE_PRESETS_BASELINE) - {HR}))
def test_no_other_role_preset_reaches_attendance(role):
    assert "attendance" not in perms.ROLE_PRESETS_BASELINE[role]["endpoints"]


@pytest.fixture
def client(monkeypatch):
    class _Uow:
        account_uuid = "acct-1"

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr(attendance_routes, "SqlAlchemyUnitOfWork", _Uow)
    monkeypatch.setattr(attendance_routes, "scans_today",
                        lambda uow, now: KioskToday(business_day=TODAY, events=[]))
    monkeypatch.setattr(attendance_routes, "attendance_analytics",
                        lambda uow, params, now: AnalyticsRead(
                            start=params.start, end=params.end, group_by=params.group_by,
                            policy=POLICY, periods=[]))
    monkeypatch.setattr(attendance_routes, "list_entries", lambda uow, params: [])
    monkeypatch.setattr(perms, "role_overrides", lambda: {})

    app = Flask(__name__)
    app.config["JWT_SECRET_KEY"] = "test-secret-key-long-enough-for-hs256"
    JWTManager(app)
    register_error_handlers(app)
    app.register_blueprint(attendance_routes.attendance_blueprint, url_prefix="/attendance")

    @app.before_request
    def _resolve_identity():
        # what the chokepoint resolves from the user row
        from flask_jwt_extended import get_jwt, verify_jwt_in_request
        verify_jwt_in_request()
        scope = ",".join(get_jwt()["scopes"])
        g.user_scopes = set(scope.split(","))
        g.user_acl = None if ADMIN in g.user_scopes else perms.preset_for_scope(scope)

    test_client = app.test_client()

    def call(path, role, method="GET", body=None):
        with app.app_context():
            token = create_access_token(identity="user-1", additional_claims={"scopes": [role]})
        return test_client.open(path, method=method, json=body,
                                headers={"Authorization": f"Bearer {token}"})

    return call


ANALYTICS = "/attendance/analytics?start=2026-11-01&end=2026-11-30&group_by=week"


def test_the_kiosk_list_is_open_to_hr(client):
    assert client("/attendance/today", HR).status_code == 200


@pytest.mark.parametrize("path", [ANALYTICS, "/attendance/policy"])
def test_analytics_and_policy_are_closed_to_hr(client, path):
    assert client(path, HR).status_code == 403


MANUAL_ENTRY = {"employee_uuid": "e", "day": "2026-11-29", "time": "16:00",
                "direction": "out", "note": "forgot to scan"}
ENTRIES = "/attendance/entries?employee_uuid=e&start=2026-11-29&end=2026-11-29"


@pytest.mark.parametrize("path, method, body", [
    (ENTRIES, "GET", None),
    ("/attendance/entries", "POST", MANUAL_ENTRY),
    ("/attendance/entries/some-entry/void", "POST", {"reason": "wrong card"}),
])
def test_corrections_are_closed_to_hr(client, path, method, body):
    """HR's preset grants attendance `create`, which is what a POST maps to at the
    chokepoint; the admin-only decorator is what keeps corrections out of reach."""
    assert client(path, HR, method, body).status_code == 403


def test_the_corrections_list_is_open_to_admins(client):
    response = client(ENTRIES, ADMIN)
    assert response.status_code == 200
    assert response.get_json() == {"entries": []}


def test_analytics_are_open_to_admins(client):
    response = client(ANALYTICS, ADMIN)
    assert response.status_code == 200
    assert response.get_json()["group_by"] == AttendanceGroupBy.WEEK.value


def test_an_unscoped_unit_of_work_is_refused_rather_than_reading_every_company():
    class _Unscoped:
        account_uuid = None

    with pytest.raises(BadRequestError):
        require_account(_Unscoped())
