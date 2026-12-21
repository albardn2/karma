"""Which trips the caller may see: every trip in the company, or only their own.

"Own" is the rule the distribution list already uses for non-admins: trips the
user created, plus trips whose start_trip setup assigned them. The choice is a
permission (`own_only` in the permissions object, see common/permissions.py), so
it is enforced here and not left to a client to filter.

A trip the caller may not see answers exactly like one that does not exist, so
nobody can probe for other people's trips by uuid.
"""
from flask import g
from flask_jwt_extended import get_jwt_identity
from sqlalchemy import false, or_, select

from app.domains.trip.list_filters import assigned_to_clause
from app.entrypoint.routes.common.errors import NotFoundError
from app.entrypoint.routes.common.permissions import is_own_only


def own_trips_clause(user):
    """SQL condition on Trip: `user` created it, started its run, or is assigned
    to it. No user matches no trip, never every trip."""
    from models.common import Trip, WorkflowExecution

    if user is None:
        return false()
    started_run = (
        select(WorkflowExecution.uuid)
        .where(
            WorkflowExecution.uuid == Trip.workflow_execution_uuid,
            WorkflowExecution.account_uuid == Trip.account_uuid,
            WorkflowExecution.created_by_uuid == user.uuid,
        )
        .correlate(Trip)
        .exists()
    )
    return or_(Trip.created_by_uuid == user.uuid, started_run, assigned_to_clause(user))


def visible_trip_filters(uow) -> list:
    """Conditions on Trip limiting it to what the caller may see; empty when
    they may see every trip."""
    if getattr(g, "is_admin", False) or not is_own_only(getattr(g, "user_acl", None), "trip"):
        return []
    user = uow.user_repository.find_one(uuid=get_jwt_identity(), is_deleted=False)
    return [own_trips_clause(user)]


def visible_trip_stop_filters(uow) -> list:
    """The same limit, as conditions on TripStop."""
    from models.common import Trip, TripStop

    limits = visible_trip_filters(uow)
    if not limits:
        return []
    return [
        TripStop.trip_uuid.in_(
            select(Trip.uuid).where(Trip.account_uuid == uow.account_uuid, *limits)
        )
    ]


def assert_trip_visible(uow, trip_uuid, message="Trip not found") -> None:
    """Raise NotFoundError unless the caller may see this trip."""
    from models.common import Trip

    limits = visible_trip_filters(uow)
    if not limits:
        return
    row = (
        uow.session.query(Trip.uuid)
        .filter(Trip.uuid == trip_uuid, Trip.account_uuid == uow.account_uuid, *limits)
        .first()
    )
    if row is None:
        raise NotFoundError(message)
