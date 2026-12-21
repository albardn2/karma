"""The "see all trips / only their own" permission.

What a refactor could quietly break: the limit being dropped (everyone sees
everything), being applied to people it was never set for (an upgrade that hides
a manager's trips), or losing the tenant correlation in the ownership SQL.
"""
import pytest
from flask import Flask, g
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.domains.trip import visibility
from app.dto.auth import UserPermissions
from app.entrypoint.routes.common import permissions as perms
from app.entrypoint.routes.common.errors import NotFoundError
from models.common import Trip


class _User:
    uuid, username = "u-1", "laila"


class _Repo:
    def __init__(self, user):
        self.user = user

    def find_one(self, **_):
        return self.user


class _Session:
    """Answers every trip lookup with `row`, recording the conditions used."""
    def __init__(self, row=None):
        self.row, self.conditions = row, ()

    def query(self, *_):
        return self

    def filter(self, *conditions):
        self.conditions = conditions
        return self

    def first(self):
        return self.row


class _Uow:
    account_uuid = "acc-1"

    def __init__(self, row=None, user=_User):
        self.session, self.user_repository = _Session(row), _Repo(user)


def _sql(clause):
    return str(clause.compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


@pytest.fixture()
def caller(monkeypatch):
    monkeypatch.setattr(visibility, "get_jwt_identity", lambda: "u-1")
    with Flask(__name__).app_context():
        def _as(acl, is_admin=False):
            g.user_acl, g.is_admin = acl, is_admin
        yield _as


OWN = {"modules": [], "endpoints": {"trip": ["read"]}, "own_only": ["trip"]}
ALL = {"modules": [], "endpoints": {"trip": ["read"]}}


@pytest.fixture()
def presets(monkeypatch):
    return lambda value: monkeypatch.setattr(perms, "resolved_role_presets", lambda: value)


@pytest.mark.parametrize("acl,is_admin", [(ALL, False), (None, False), (None, True), (OWN, True)])
def test_no_limit_unless_the_checklist_sets_one(caller, acl, is_admin):
    # permissions saved before this existed have no own_only: nobody loses trips
    caller(acl, is_admin)
    uow = _Uow(row=None)
    assert visibility.visible_trip_filters(uow) == []
    assert visibility.visible_trip_stop_filters(uow) == []
    visibility.assert_trip_visible(uow, "t-1")


def test_own_trips_are_created_started_or_assigned():
    sql = _sql(select(Trip.uuid).where(visibility.own_trips_clause(_User)))
    assert "trip.created_by_uuid = 'u-1'" in sql
    assert "workflow_execution.created_by_uuid = 'u-1'" in sql
    assert "workflow_execution.account_uuid = trip.account_uuid" in sql
    assert "IN ('u-1', 'laila')" in sql
    # one outer trip row: a second copy inside an EXISTS would match every trip
    assert sql.count("FROM trip ") == 1


def test_an_unknown_caller_sees_nothing(caller):
    caller(OWN)
    [clause] = visibility.visible_trip_filters(_Uow(user=None))
    assert _sql(clause) == "false"


def test_someone_elses_trip_looks_missing(caller):
    caller(OWN)
    with pytest.raises(NotFoundError):
        visibility.assert_trip_visible(_Uow(row=None), "t-1")
    visibility.assert_trip_visible(_Uow(row=("t-1",)), "t-1")


def test_the_stop_limit_names_the_tenant(caller):
    caller(OWN)
    [clause] = visibility.visible_trip_stop_filters(_Uow())
    assert "trip.account_uuid = 'acc-1'" in _sql(clause)


def test_only_known_resources_can_be_limited():
    assert UserPermissions(own_only=["trip"]).own_only == ["trip"]
    with pytest.raises(ValidationError):
        UserPermissions(own_only=["customer"])


def test_a_role_limit_reaches_its_followers(presets):
    presets({"driver": OWN})
    assert perms.is_own_only(perms.preset_for_scope("driver"), "trip")


def test_combined_roles_keep_the_limit_only_if_every_granting_role_has_it(presets):
    presets({"driver": OWN, "operator": ALL, "hr": {"modules": ["hr"], "endpoints": {}}})
    assert not perms.is_own_only(perms.preset_for_scope("driver,operator"), "trip")
    # hr grants no trips, so it must not lift the driver's limit
    assert perms.is_own_only(perms.preset_for_scope("driver,hr"), "trip")


def test_a_copy_of_the_role_is_not_a_customisation(presets):
    presets({"driver": {"modules": ["a", "b"], "endpoints": {"trip": ["read", "create"]}}})
    copy = {"modules": ["b", "a"], "endpoints": {"trip": ["create", "read"], "task": []}, "own_only": []}
    assert not perms.differs_from_role(copy, "driver")
    assert not perms.differs_from_role(None, "driver")
    assert perms.differs_from_role({**copy, "modules": ["a"]}, "driver")
    assert perms.differs_from_role({**copy, "own_only": ["trip"]}, "driver")


@pytest.mark.parametrize("trip_row,refused", [(None, True), (("t-1",), False)])
def test_someone_elses_stop_cannot_be_edited_or_deleted(caller, trip_row, refused):
    # the check both the PUT and the DELETE stop routes run before their domain call
    from types import SimpleNamespace
    from app.entrypoint.routes.trip_stop.routes import _assert_stop_visible

    caller(OWN)
    uow = _Uow(row=trip_row)
    uow.trip_stop_repository = _Repo(SimpleNamespace(trip_uuid="t-1"))
    if refused:
        with pytest.raises(NotFoundError):
            _assert_stop_visible(uow, "s-1")
    else:
        _assert_stop_visible(uow, "s-1")
