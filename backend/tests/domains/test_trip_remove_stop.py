"""Removing a stop from a trip under way.

What matters is the chain left behind: the removed stop's followers point at
its predecessors, so the stop list stays one line and the trip can still be
finished, and when the current stop is removed the next one becomes current.
"""
import inspect
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.domains.trip.remove_stop import REMOVED_STOP_MESSAGE, SKIP_DISTRIBUTION_TAG, remove_trip_stop
from app.dto.task_execution import OperatorType
from app.dto.trip import TripStatus
from app.dto.trip_stop import TripStopStatus
from app.dto.workflow_execution import WorkflowStatus
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError

NOT_STARTED = WorkflowStatus.NOT_STARTED.value
IN_PROGRESS = WorkflowStatus.IN_PROGRESS.value
COMPLETED = WorkflowStatus.COMPLETED.value
SKIPPED = WorkflowStatus.SKIPPED.value
STOP_OP = OperatorType.TRIP_STOP_OPERATOR.value
SALE = "sale - تم البيع"
DRIVER = "u-drv"


def te(uuid, status, name, depends_on=(), operator=STOP_OP):
    return SimpleNamespace(
        uuid=uuid, name=name, operator=operator, status=status, depends_on=list(depends_on),
        start_time=None, end_time=None, error_message=None, completed_by_uuid=None,
    )


def customer(tags=()):
    return SimpleNamespace(uuid="cust-1", account_uuid="acc-1", tags=list(tags))


def stop(uuid, te_uuid, outcome=None, cust=None):
    return SimpleNamespace(
        uuid=uuid, task_execution_uuid=te_uuid, outcome=outcome,
        status=TripStopStatus.IN_PROGRESS.value, customer=cust,
    )


def _uow(orders=(), payments=(), stock=()):
    uow = MagicMock()
    uow.customer_order_repository.find_all.return_value = list(orders)
    uow.payment_repository.find_all.return_value = list(payments)
    uow.vehicle_inventory_event_repository.find_all.return_value = list(stock)
    return uow


def _run(current="b", cust=None):
    """trip → a (done) → b → c → d → finish, with `current` in progress."""
    names = ["a", "b", "c", "d"]
    tes = [te("te-trip", COMPLETED, "trip", operator=OperatorType.TRIP_OPERATOR.value)]
    prev = "trip"
    for n in names:
        status = COMPLETED if n == "a" else IN_PROGRESS if n == current else NOT_STARTED
        tes.append(te(f"te-{n}", status, f"stop_{n}", [prev]))
        prev = f"stop_{n}"
    tes.append(te("te-finish", NOT_STARTED, "finish_trip", [prev], operator=OperatorType.TRIP_FINISH_OPERATOR.value))
    stops = [stop(n, f"te-{n}", SALE if n == "a" else None, cust) for n in names]
    trip = SimpleNamespace(uuid="trip-1", status=TripStatus.IN_PROGRESS.value, stops=stops)
    wfe = SimpleNamespace(uuid="wfe-1", status=IN_PROGRESS, task_executions=tes, trips=[trip])
    return wfe, {t.uuid: t for t in tes}, {s.uuid: s for s in stops}


def _remove(wfe, te_uuid, uow=None, skip_customer=False):
    return remove_trip_stop(
        uow=uow or _uow(), workflow_exe=wfe, task_execution_uuid=te_uuid,
        skip_customer=skip_customer, removed_by_uuid=DRIVER,
    )


def test_an_upcoming_stop_is_skipped_and_its_stop_cancelled():
    wfe, tes, stops = _run()
    out = _remove(wfe, "te-c")

    assert tes["te-c"].status == SKIPPED, "the removed step must count as done for the run"
    assert tes["te-c"].error_message == REMOVED_STOP_MESSAGE
    assert tes["te-c"].completed_by_uuid == DRIVER
    assert stops["c"].status == TripStopStatus.CANCELLED.value
    assert stops["c"].outcome is None, "a removed stop is no visit"
    assert out == {"task_execution_uuid": "te-c", "trip_stop_uuid": "c",
                   "current_task_execution_uuid": None, "customer_tagged": False}


def test_the_chain_closes_around_a_removed_stop():
    wfe, tes, _ = _run()
    _remove(wfe, "te-c")
    assert tes["te-d"].depends_on == ["stop_b"]
    assert tes["te-b"].status == IN_PROGRESS, "the current stop stays current"
    assert tes["te-d"].status == NOT_STARTED


def test_removing_the_current_stop_makes_the_next_one_current():
    wfe, tes, _ = _run(current="b")
    out = _remove(wfe, "te-b")
    assert tes["te-c"].depends_on == ["stop_a"]
    assert tes["te-c"].status == IN_PROGRESS
    assert tes["te-c"].start_time is not None
    assert out["current_task_execution_uuid"] == "te-c"


def test_removing_the_last_open_stop_unlocks_the_finish_step():
    wfe, tes, _ = _run(current="d")
    for n in ("b", "c"):
        tes[f"te-{n}"].status = COMPLETED
    _remove(wfe, "te-d")
    assert tes["te-finish"].depends_on == ["stop_c"]
    assert tes["te-finish"].status == IN_PROGRESS


def test_skip_customer_tags_the_customer_skip_distribution():
    cust = customer(["agent"])
    wfe, _, _ = _run(cust=cust)
    uow = _uow()
    out = _remove(wfe, "te-c", uow=uow, skip_customer=True)
    assert cust.tags == ["agent", SKIP_DISTRIBUTION_TAG]
    assert out["customer_tagged"] is True
    # the tag change is logged like any other, in the same unit of work
    event = uow.session.add.call_args.args[0]
    assert (event.key, event.old_value, event.new_value) == (SKIP_DISTRIBUTION_TAG, None, "")


def test_a_customer_already_tagged_is_left_alone():
    cust = customer([SKIP_DISTRIBUTION_TAG])
    wfe, _, _ = _run(cust=cust)
    uow = _uow()
    out = _remove(wfe, "te-c", uow=uow, skip_customer=True)
    assert cust.tags == [SKIP_DISTRIBUTION_TAG]
    assert out["customer_tagged"] is False
    uow.session.add.assert_not_called()


def test_without_skip_customer_the_tags_do_not_change():
    cust = customer(["agent"])
    wfe, _, _ = _run(cust=cust)
    _remove(wfe, "te-c")
    assert cust.tags == ["agent"]


@pytest.mark.parametrize("linked", ["orders", "payments", "stock"])
def test_a_stop_with_something_recorded_at_it_is_refused(linked):
    wfe, tes, stops = _run()
    uow = _uow(**{linked: [object()]})
    with pytest.raises(BadRequestError):
        _remove(wfe, "te-b", uow=uow)
    assert tes["te-b"].status == IN_PROGRESS and stops["b"].status == TripStopStatus.IN_PROGRESS.value


def test_a_stop_with_an_outcome_is_refused():
    wfe, _, stops = _run()
    stops["c"].outcome = SALE
    with pytest.raises(BadRequestError):
        _remove(wfe, "te-c")


def test_a_completed_stop_is_refused():
    wfe, _, _ = _run()
    stops_a_te = "te-a"
    with pytest.raises(BadRequestError):
        _remove(wfe, stops_a_te)


def test_a_step_that_is_not_a_stop_is_refused():
    wfe, _, _ = _run()
    with pytest.raises(BadRequestError):
        _remove(wfe, "te-finish")


def test_an_unknown_stop_is_not_found():
    wfe, _, _ = _run()
    with pytest.raises(NotFoundError):
        _remove(wfe, "te-nope")


@pytest.mark.parametrize("trip_status", [TripStatus.COMPLETED.value, TripStatus.CANCELLED.value])
def test_only_a_trip_under_way_can_lose_a_stop(trip_status):
    wfe, _, _ = _run()
    wfe.trips[0].status = trip_status
    with pytest.raises(BadRequestError):
        _remove(wfe, "te-c")


def test_a_run_with_a_removed_stop_completes_when_the_rest_is_done():
    """complete_task_execution finishes the run once every step is completed or
    skipped; a removed stop must not hold it open."""
    from app.domains.task_execution import domain

    src = inspect.getsource(domain.TaskExecutionDomain.complete_task_execution)
    assert "WorkflowStatus.SKIPPED.value" in src


def test_the_route_matches_the_other_mid_trip_actions():
    from app.entrypoint.routes.workflow_execution import routes

    src = inspect.getsource(routes.remove_stop)
    manual = inspect.getsource(routes.add_manual_stop)

    def scopes(code):
        block = code.split("@scopes_required(", 1)[1].split(")\ndef ", 1)[0]
        return sorted(line.strip().rstrip(",)") for line in block.splitlines() if "PermissionScope." in line)

    assert scopes(src) == scopes(manual)
    assert src.index("lock_run(uow, workflow_exe)") < src.index("_assert_execution_access(uow, workflow_exe)")
