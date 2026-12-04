"""Removing a stop from a trip that is under way.

A stop the driver will not visit (the shop has closed down, the customer asked
not to be called on) is taken off the trip rather than left open. The row is
kept, so the office still sees that the stop was planned and removed:

  * the trip_stop is CANCELLED, as skip-and-finish leaves a stop nobody reached.
    It gets no outcome, so it counts as no visit (customer/visit_dates.py),
    moves no tags, and returns the customer to the routing pool;
  * its task execution is SKIPPED, a step deliberately left out. A finished run
    counts it as done (TaskExecutionDomain.complete_task_execution), where a
    cancelled one would keep the run in progress forever;
  * the depends_on chain is closed around it, exactly as _promote_stop_to_current
    closes the gap it leaves, and when the removed stop was the current one the
    next step whose dependencies are all completed becomes current.

Only a stop nothing was recorded at can be removed: an outcome, an order, a
payment or a stock movement on it means it was worked, and removing it would
hide a real visit.

Optionally the customer is tagged skip_distribution, the predefined tag a
routing strategy's filters can exclude.
"""
from datetime import datetime
from typing import Optional

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.customer.tag_history import record_tag_changes
from app.domains.task_execution.domain import TaskExecutionDomain
from app.dto.customer import normalize_tags
from app.dto.task_execution import OperatorType
from app.dto.trip import TripStatus
from app.dto.trip_stop import TripStopStatus
from app.dto.workflow_execution import WorkflowStatus
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError

REMOVED_STOP_MESSAGE = "Removed from the trip before it was visited"
SKIP_DISTRIBUTION_TAG = "skip_distribution"

_REMOVABLE_TE_STATUSES = (WorkflowStatus.NOT_STARTED.value, WorkflowStatus.IN_PROGRESS.value)


def _dedupe(names: list[str]) -> list[str]:
    return list(dict.fromkeys(names))


def _assert_trip_under_way(workflow_exe):
    if workflow_exe.status != WorkflowStatus.IN_PROGRESS.value:
        raise BadRequestError(f"Trip run is not in progress (status: {workflow_exe.status})")
    if not workflow_exe.trips:
        raise BadRequestError("This workflow execution has no trip yet")
    trip = workflow_exe.trips[0]
    if trip.status != TripStatus.IN_PROGRESS.value:
        raise BadRequestError(f"Trip is not in progress (status: {trip.status})")
    return trip


def _find_target(workflow_exe, trip, task_execution_uuid: str):
    target = next((te for te in workflow_exe.task_executions if te.uuid == task_execution_uuid), None)
    if target is None:
        raise NotFoundError("Stop not found on this trip")
    if getattr(target, "operator", None) != OperatorType.TRIP_STOP_OPERATOR.value:
        raise BadRequestError("Target task is not a trip stop")
    if target.status not in _REMOVABLE_TE_STATUSES:
        raise BadRequestError(f"Only an upcoming or current stop can be removed (status: {target.status})")
    stop = next((s for s in trip.stops if s.task_execution_uuid == target.uuid), None)
    if stop is None:
        raise NotFoundError("Stop not found on this trip")
    return target, stop


def _assert_not_worked(uow: SqlAlchemyUnitOfWork, stop):
    if (stop.outcome or "").strip():
        raise BadRequestError("This stop already has an outcome, so it cannot be removed")
    linked = (
        uow.customer_order_repository.find_all(limit=1, trip_stop_uuid=stop.uuid, is_deleted=False)
        or uow.payment_repository.find_all(limit=1, trip_stop_uuid=stop.uuid, is_deleted=False)
        or uow.vehicle_inventory_event_repository.find_all(limit=1, trip_stop_uuid=stop.uuid, is_deleted=False)
    )
    if linked:
        raise BadRequestError("An order, payment or stock movement was recorded at this stop, so it cannot be removed")


def _close_gap(uow: SqlAlchemyUnitOfWork, workflow_exe, target) -> list:
    """Point whatever followed `target` at its predecessors; returns those steps."""
    followers = []
    for te in workflow_exe.task_executions:
        if te.uuid == target.uuid or target.name not in (te.depends_on or []):
            continue
        te.depends_on = _dedupe([d for d in te.depends_on if d != target.name] + list(target.depends_on or []))
        uow.task_execution_repository.save(model=te, commit=False)
        followers.append(te)
    return followers


def _start_ready_followers(uow: SqlAlchemyUnitOfWork, workflow_exe, followers: list) -> Optional[str]:
    """Start each follower whose dependencies are all completed; returns the uuid
    of the stop (or step) that is current now, if any."""
    status_by_name = {te.name: te.status for te in workflow_exe.task_executions}
    started = None
    for te in followers:
        if te.status != WorkflowStatus.NOT_STARTED.value:
            continue
        if all(status_by_name.get(dep) == WorkflowStatus.COMPLETED.value for dep in te.depends_on or []):
            TaskExecutionDomain.mark_dependent_task_in_progress(uow=uow, dependent_task=te)
            started = started or te.uuid
    return started


def _tag_skip_distribution(uow: SqlAlchemyUnitOfWork, customer, tagged_by_uuid: Optional[str]) -> bool:
    old_tags = list(customer.tags or [])
    if SKIP_DISTRIBUTION_TAG in old_tags:
        return False
    new_tags = normalize_tags(old_tags + [SKIP_DISTRIBUTION_TAG])
    record_tag_changes(
        uow,
        customer_uuid=customer.uuid,
        account_uuid=customer.account_uuid,
        created_by_uuid=tagged_by_uuid,
        old_tags=old_tags,
        new_tags=new_tags,
    )
    customer.tags = new_tags
    uow.customer_repository.save(customer, commit=False)
    return True


def remove_trip_stop(
    uow: SqlAlchemyUnitOfWork,
    workflow_exe,
    task_execution_uuid: str,
    skip_customer: bool,
    removed_by_uuid: Optional[str],
) -> dict:
    """Take a stop off the trip in the caller's unit of work. Raises before
    writing anything unless the trip is under way and the stop was not worked."""
    trip = _assert_trip_under_way(workflow_exe)
    target, stop = _find_target(workflow_exe, trip, task_execution_uuid)
    _assert_not_worked(uow, stop)
    was_current = target.status == WorkflowStatus.IN_PROGRESS.value

    followers = _close_gap(uow, workflow_exe, target)
    target.status = WorkflowStatus.SKIPPED.value
    target.end_time = datetime.now()
    target.error_message = REMOVED_STOP_MESSAGE
    target.completed_by_uuid = removed_by_uuid
    uow.task_execution_repository.save(model=target, commit=False)

    stop.status = TripStopStatus.CANCELLED.value
    uow.trip_stop_repository.save(stop, commit=False)

    current_uuid = _start_ready_followers(uow, workflow_exe, followers) if was_current else None

    tagged = False
    if skip_customer and stop.customer is not None:
        tagged = _tag_skip_distribution(uow, stop.customer, removed_by_uuid)

    return {
        "task_execution_uuid": target.uuid,
        "trip_stop_uuid": stop.uuid,
        "current_task_execution_uuid": current_uuid,
        "customer_tagged": tagged,
    }
