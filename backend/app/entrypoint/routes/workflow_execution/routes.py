# app/entrypoint/routes/workflow.py
from flask import Blueprint, request, jsonify
from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.entrypoint.routes.common.errors import NotFoundError, BadRequestError
from app.dto.workflow import (
    WorkflowCreate,
    WorkflowRead,
    WorkflowUpdate,
    WorkflowListParams,
    WorkflowPage
)
from models.common import Workflow as WorkflowModel
from app.entrypoint.routes.workflow_execution import workflow_execution_blueprint
from app.dto.auth import PermissionScope
from app.entrypoint.routes.common.auth import scopes_required
from app.entrypoint.routes.common.auth import add_logged_user_to_payload
from flask_jwt_extended import get_jwt_identity, jwt_required
from app.domains.workflow.domain import WorkflowDomain
from app.dto.workflow import WorkflowTags
from app.domains.workflow_execution.domain import WorkflowExecutionDomain
from app.domains.workflow_execution.run_lock import lock_run
from app.dto.workflow_execution import (
    WorkflowExecutionCreate,
    WorkflowExecutionRead,
    WorkflowStatus,
    WorkflowExecutionListParams,
    WorkflowExecutionPage
)

from models.common import WorkflowExecution as WorkflowExecutionModel
from app.entrypoint.routes.common.idempotency import idempotent


def _assert_execution_access(uow, workflow_exe):
    """Guard object-level access to a workflow execution. Admins may touch any
    trip; non-admins may only act on trips they created or are assigned to
    (the start_trip setup stores the assignee in result.assigned_user_uuid).
    Mirrors the list endpoint's owned_or_assigned_filter. Raises NotFoundError
    (rather than 403) so a caller can't enumerate other users' trips by UUID.
    """
    current_user = uow.user_repository.find_one(uuid=get_jwt_identity(), is_deleted=False)
    if not current_user:
        raise NotFoundError("User not found")
    if current_user.is_admin:
        return
    if workflow_exe.created_by_uuid == current_user.uuid:
        return
    values = {current_user.uuid, current_user.username}
    for te in workflow_exe.task_executions:
        if te.operator == "start_trip_operator":
            if (te.result or {}).get("assigned_user_uuid") in values:
                return
    raise NotFoundError(f"workflow_exe not found with uuid: {workflow_exe.uuid}")


def _promote_stop_to_current(uow, workflow_exe, target):
    """Splice a not_started trip_stop task execution to the front of the pending
    chain (it becomes the current stop) and demote the previously-current stop
    to next in line. The gap the target leaves is closed by re-pointing whatever
    followed it at the target's old predecessor, so the linear depends_on chain
    the frontend renders from stays intact. No-op if `target` is already current.
    """
    from datetime import datetime
    from app.dto.task_execution import OperatorType

    tasks = list(workflow_exe.task_executions)
    current = next(
        (te for te in tasks
         if te.operator == OperatorType.TRIP_STOP_OPERATOR.value
         and te.status == WorkflowStatus.IN_PROGRESS.value),
        None,
    )
    if current is not None and current.uuid == target.uuid:
        return  # already the current stop

    target_name = target.name
    target_pred_names = list(target.depends_on or [])  # what the target follows today

    def _dedupe(names):
        seen, out = set(), []
        for n in names:
            if n not in seen:
                seen.add(n)
                out.append(n)
        return out

    # 1) close the gap the target leaves: whatever depended on the target now
    #    depends on the target's predecessor instead.
    for te in tasks:
        if te.uuid == target.uuid or (current is not None and te.uuid == current.uuid):
            continue
        if te.depends_on and target_name in te.depends_on:
            te.depends_on = _dedupe(
                [d for d in te.depends_on if d != target_name] + target_pred_names
            )
            if te.status == WorkflowStatus.IN_PROGRESS.value:
                te.status = WorkflowStatus.NOT_STARTED.value
                te.start_time = None
            uow.task_execution_repository.save(model=te, commit=False)

    # 2) splice the target to the front (right after the current stop's anchor)
    #    and activate it.
    if current is not None:
        target.depends_on = list(current.depends_on or [])
    target.status = WorkflowStatus.IN_PROGRESS.value
    target.start_time = datetime.now()
    uow.task_execution_repository.save(model=target, commit=False)

    # 3) put the previously-current stop right behind the target.
    if current is not None:
        current.depends_on = [target_name]
        current.status = WorkflowStatus.NOT_STARTED.value
        current.start_time = None
        uow.task_execution_repository.save(model=current, commit=False)


@workflow_execution_blueprint.route("/", methods=["POST"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.ACCOUNTANT.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value
)
def create_workflow_execution():
    current_user_uuid = get_jwt_identity()
    data = request.get_json()
    payload = WorkflowExecutionCreate(**data)
    with SqlAlchemyUnitOfWork() as uow:
        add_logged_user_to_payload(uow=uow, user_uuid=current_user_uuid, payload=payload)
        dto = WorkflowExecutionDomain.create_workflow_execution(uow=uow, payload=payload)
        uow.commit()
    return jsonify(dto.model_dump(mode="json")), 201

def _trip_name_for(workflow_exe):
    """The run's name for the execution lists.

    Prefers the trip's own name. Falls back to what was typed on the start-trip
    form, which covers the window between the execution being created and
    CreateTripOperator running — otherwise a just-started run would show no name
    for the few seconds before its trip exists. Returns None when neither is set,
    and each client keeps the label it shows today.
    """
    for trip in (workflow_exe.trips or []):
        if not trip.is_deleted and trip.name:
            return trip.name
    for task_exe in (workflow_exe.task_executions or []):
        if task_exe.operator == "start_trip_operator":
            typed = (task_exe.result or {}).get("trip_name")
            if typed and str(typed).strip():
                return str(typed).strip()
            break
    return None


@workflow_execution_blueprint.route("/<string:uuid>", methods=["GET"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.ACCOUNTANT.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value)
def get_workflow_execution(uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        workflow_exe = uow.workflow_execution_repository.find_one(uuid=uuid, is_deleted=False)
        if not workflow_exe:
            raise NotFoundError(f"workflow_exe not found with uuid: {uuid}")

        read = WorkflowExecutionRead.from_orm(workflow_exe)
        read.trip_name = _trip_name_for(workflow_exe)
        dto = read.model_dump(mode="json")
    return jsonify(dto), 200


@workflow_execution_blueprint.route("/<string:uuid>/manual-stop", methods=["POST"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value)
@idempotent
def add_manual_stop(uuid: str):
    """Add an ad-hoc trip stop mid-trip: picks an existing customer or creates
    a new one on the spot, then creates the stop + its trip_stop task."""
    from datetime import datetime
    from app.dto.trip_stop import ManualStopCreate
    from app.dto.trip import TripStatus
    from app.dto.task_execution import OperatorType
    from app.dto.customer import CustomerCreate, CustomerRead
    from app.domains.customer.auto_tags import with_default_sale_tag
    from app.domains.customer.tag_history import record_tag_changes
    from models.common import Customer as CustomerModel
    from app.utils.geom_utils import lat_lon_to_wkt
    from app.domains.task_execution.workflow_operators.create_trip_operator import create_trip_stop_with_task
    from app.domains.trip_stop.driver_location import device_location_from_lat_lon, record_driver_location
    from app.dto.trip_stop import TripStopOrigin

    current_uuid = get_jwt_identity()
    payload = ManualStopCreate(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        workflow_exe = uow.workflow_execution_repository.find_one(uuid=uuid, is_deleted=False)
        if not workflow_exe:
            raise NotFoundError(f"workflow_exe not found with uuid: {uuid}")
        # a stop added while the trip is being finished must wait and then be
        # refused by the trip-status check below — not land, open, on a
        # finished trip (see app/domains/workflow_execution/run_lock.py)
        lock_run(uow, workflow_exe)
        _assert_execution_access(uow, workflow_exe)
        trips = workflow_exe.trips
        if not trips:
            raise BadRequestError("This workflow execution has no trip yet")
        trip = trips[0]
        if trip.status != TripStatus.IN_PROGRESS.value:
            raise BadRequestError(f"Trip is not in progress (status: {trip.status})")

        # resolve or create the customer
        created_customer = None
        if payload.customer_uuid:
            customer = uow.customer_repository.find_one(uuid=payload.customer_uuid, is_deleted=False)
            if not customer:
                raise NotFoundError("Customer not found")
            # if this customer is already an active stop on the trip, don't add a
            # duplicate — promote it to current (or no-op if it's already current).
            existing_tes = []
            for s in trip.stops:
                if s.customer_uuid == customer.uuid and s.task_execution_uuid:
                    te = uow.task_execution_repository.find_one(uuid=s.task_execution_uuid)
                    if te is not None:
                        existing_tes.append(te)
            already_current = next(
                (te for te in existing_tes if te.status == WorkflowStatus.IN_PROGRESS.value), None
            )
            if already_current is not None:
                return jsonify({
                    "status": "already_current",
                    "task_execution_uuid": already_current.uuid,
                    "customer": CustomerRead.from_orm(customer).model_dump(mode="json"),
                }), 200
            pending = next(
                (te for te in existing_tes if te.status == WorkflowStatus.NOT_STARTED.value), None
            )
            if pending is not None:
                _promote_stop_to_current(uow, workflow_exe, pending)
                uow.commit()
                return jsonify({
                    "status": "promoted",
                    "task_execution_uuid": pending.uuid,
                    "customer": CustomerRead.from_orm(customer).model_dump(mode="json"),
                }), 200
        else:
            customer_create = CustomerCreate(**payload.customer)
            customer_create.created_by_uuid = current_uuid
            # a deleted customer's email is free to reuse; find_first, because a
            # deleted and a live row may now share one and find_one would raise
            if customer_create.email_address and uow.customer_repository.find_first(
                    email_address=customer_create.email_address, is_deleted=False):
                raise BadRequestError(f"Customer with email {customer_create.email_address} already exists")
            data = customer_create.model_dump()
            if data.get("tags") is None:
                data["tags"] = []
            # a customer added at the door is created here rather than through
            # POST /customer, so seed the same starting sale state — otherwise
            # exactly the cohort about to be sold to would start with no
            # customer_sale key, and their first order would register as
            # (absent -> one_time_sale) in a different bucket from everyone
            # else's (no_sale -> one_time_sale)
            data["tags"] = with_default_sale_tag(data["tags"])
            customer = CustomerModel(**data)
            uow.customer_repository.save(model=customer, commit=False)
            created_customer = customer

        # a customer created here, or one whose location is backfilled below, sits
        # wherever the driver is standing, so the stop cannot be checked against
        # the driver's position
        located_here = created_customer is not None or customer.coordinates is None
        # the stop needs coordinates; backfill from the request (device location)
        if customer.coordinates is None:
            if not payload.coordinates:
                raise BadRequestError("Customer has no coordinates; provide `coordinates` (lat,lon)")
            customer.coordinates = lat_lon_to_wkt(coords=payload.coordinates)
            uow.customer_repository.save(model=customer, commit=False)

        # flush + refresh so coordinates round-trips to a geometry element
        # (downstream code calls to_shape() on it)
        uow.session.flush()
        uow.session.refresh(customer)

        # now that the PK exists, log the starting tags the same way POST
        # /customer does, so a customer added at the door has the same opening
        # entry in their tag history as one added from the office
        if created_customer is not None:
            record_tag_changes(
                uow,
                customer_uuid=created_customer.uuid,
                account_uuid=created_customer.account_uuid,
                created_by_uuid=current_uuid,
                old_tags=[],
                new_tags=created_customer.tags,
            )

        existing_indexes = [s.index for s in trip.stops if s.index is not None]
        next_index = (max(existing_indexes) + 1) if existing_indexes else 0

        trip_op_exe = next(
            (te for te in workflow_exe.task_executions if te.operator == OperatorType.TRIP_OPERATOR.value),
            None,
        )

        # splice the new stop into the execution chain: it follows the latest
        # finished chain task, and whatever previously followed that task is
        # rewired to depend on the new stop — so the flow continues through it.
        chain_ops = (OperatorType.TRIP_OPERATOR.value, OperatorType.TRIP_STOP_OPERATOR.value)
        completed_chain = [
            te for te in workflow_exe.task_executions
            if te.operator in chain_ops and te.status == WorkflowStatus.COMPLETED.value
        ]
        anchor = (
            max(completed_chain, key=lambda te: te.end_time or te.created_at)
            if completed_chain else trip_op_exe
        )
        successors = [
            te for te in workflow_exe.task_executions
            if anchor is not None
            and te.uuid != anchor.uuid
            and te.depends_on and anchor.name in te.depends_on
            and te.status in (WorkflowStatus.NOT_STARTED.value, WorkflowStatus.IN_PROGRESS.value)
        ]

        task_create, task_execution = create_trip_stop_with_task(
            uow=uow,
            workflow_execution=workflow_exe,
            customer=customer,
            created_by_uuid=current_uuid,
            index=next_index,
            depends_on=[anchor.name] if anchor is not None else [],
            parent_task_execution_uuid=trip_op_exe.uuid if trip_op_exe else None,
            origin=TripStopOrigin.MANUAL_LOCATED_HERE if located_here else TripStopOrigin.MANUAL,
        )
        new_stop = uow.trip_stop_repository.find_one(task_execution_uuid=task_execution.uuid)
        record_driver_location(
            new_stop,
            payload.device_location or device_location_from_lat_lon(payload.coordinates),
        )

        # the new stop is current when its anchor is already done
        new_exe_model = uow.task_execution_repository.find_one(uuid=task_execution.uuid)
        if anchor is not None and anchor.status == WorkflowStatus.COMPLETED.value:
            new_exe_model.status = WorkflowStatus.IN_PROGRESS.value
            new_exe_model.start_time = datetime.now()
            uow.task_execution_repository.save(model=new_exe_model, commit=False)

        # re-point the old successors (next stop / finish_trip) at the new stop
        for succ in successors:
            succ.depends_on = [task_create.name]
            if succ.status == WorkflowStatus.IN_PROGRESS.value:
                succ.status = WorkflowStatus.NOT_STARTED.value
                succ.start_time = None
            uow.task_execution_repository.save(model=succ, commit=False)

        uow.commit()
        result = {
            "status": "added",
            "task_execution_uuid": task_execution.uuid,
            "customer": CustomerRead.from_orm(customer).model_dump(mode="json"),
        }
    return jsonify(result), 201


@workflow_execution_blueprint.route("/<string:uuid>/set-current-stop", methods=["POST"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value)
def set_current_stop(uuid: str):
    """Promote an upcoming trip stop to be the current one.

    The target stop is spliced to the front of the pending chain (right after
    the last completed task the trip is currently at), and the previously
    "current" stop becomes the next one in line. The gap the target leaves
    behind is closed by re-pointing whatever followed it at the target's old
    predecessor. Everything is expressed through `depends_on` (task names), so
    the linear chain the frontend renders from stays intact.
    """
    from app.dto.task_execution import OperatorType
    from app.dto.workflow_execution import SetCurrentStopParams

    params = SetCurrentStopParams(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        workflow_exe = uow.workflow_execution_repository.find_one(uuid=uuid, is_deleted=False)
        if not workflow_exe:
            raise NotFoundError(f"workflow_exe not found with uuid: {uuid}")
        # rewires the stop chain, so it must not interleave with another writer
        # of this run (app/domains/workflow_execution/run_lock.py)
        lock_run(uow, workflow_exe)
        _assert_execution_access(uow, workflow_exe)

        tasks = list(workflow_exe.task_executions)
        target = next((te for te in tasks if te.uuid == params.task_execution_uuid), None)
        if target is None:
            raise NotFoundError("Target stop not found on this trip")
        if target.operator != OperatorType.TRIP_STOP_OPERATOR.value:
            raise BadRequestError("Target task is not a trip stop")
        if target.status == WorkflowStatus.IN_PROGRESS.value:
            raise BadRequestError("Stop is already the current stop")
        if target.status != WorkflowStatus.NOT_STARTED.value:
            raise BadRequestError(
                f"Only an upcoming stop can be made current (status: {target.status})"
            )

        # the stop currently being worked — there is exactly one during a trip
        current = next(
            (te for te in tasks
             if te.operator == OperatorType.TRIP_STOP_OPERATOR.value
             and te.status == WorkflowStatus.IN_PROGRESS.value),
            None,
        )
        if current is None:
            raise BadRequestError("No current stop to reorder against")

        _promote_stop_to_current(uow, workflow_exe, target)

        uow.commit()
        result = {
            "current_task_execution_uuid": target.uuid,
            "previous_task_execution_uuid": current.uuid,
        }
    return jsonify(result), 200

@workflow_execution_blueprint.route("/<string:uuid>/resort-stops", methods=["POST"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value)
def resort_stops(uuid: str):
    """Reorder the remaining stops nearest-first from the caller's position.

    Rewires the depends_on chain (the order the driver is actually unlocked
    in), renumbers trip_stop.index, and refreshes the route step's stored
    waypoints/route_coordinates so both clients' maps draw the path that is
    now planned rather than the one computed at setup.
    """
    from app.domains.trip.stop_resort import resort_pending_stops
    from app.dto.task_execution import OperatorType
    from app.dto.trip import TripStatus
    from app.dto.workflow_execution import ResortStopsParams

    params = ResortStopsParams(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        workflow_exe = uow.workflow_execution_repository.find_one(uuid=uuid, is_deleted=False)
        if not workflow_exe:
            raise NotFoundError(f"workflow_exe not found with uuid: {uuid}")
        # rewires the stop chain, so it must not interleave with another writer
        # of this run (app/domains/workflow_execution/run_lock.py). Held across
        # the road-path calls too — they are capped (stop_resort.LEG_TIMEOUT_SECONDS,
        # MAX_ROUTED_LEGS), and a re-sort that rewired stops a concurrent
        # skip-and-finish had just cancelled would reopen them on a finished run.
        lock_run(uow, workflow_exe)
        _assert_execution_access(uow, workflow_exe)
        trips = workflow_exe.trips
        if not trips:
            raise BadRequestError("This workflow execution has no trip yet")
        if trips[0].status != TripStatus.IN_PROGRESS.value:
            raise BadRequestError(f"Trip is not in progress (status: {trips[0].status})")

        result = resort_pending_stops(
            uow=uow,
            workflow_exe=workflow_exe,
            latitude=params.latitude,
            longitude=params.longitude,
        )

        # the maps read waypoints/route_coordinates off the route step's result,
        # so the freshly planned path belongs there — keeping customer_uuids
        # untouched, since that is what the trip was built from
        route_exe = next(
            (te for te in workflow_exe.task_executions
             if te.operator == OperatorType.TRIP_ROUTE_OPERATOR.value),
            None,
        )
        if route_exe is not None:
            stored = dict(route_exe.result or {})
            stored["waypoints"] = [list(p) for p in result["waypoints"]]
            stored["route_coordinates"] = [list(p) for p in result["route_coordinates"]]
            route_exe.result = stored
            uow.task_execution_repository.save(model=route_exe, commit=False)

        uow.commit()
    return jsonify({
        "task_execution_uuids": result["task_execution_uuids"],
        "current_task_execution_uuid": result["current_task_execution_uuid"],
        "stop_count": len(result["task_execution_uuids"]),
        "waypoints": [list(p) for p in result["waypoints"]],
        "route_coordinates": [list(p) for p in result["route_coordinates"]],
    }), 200



@workflow_execution_blueprint.route("/<string:uuid>/navigation-leg", methods=["POST"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value)
def navigation_leg(uuid: str):
    """The road from the driver's position to one stop, for the app's driving view.

    Reads only. A POST so the driver's position travels in the body and stays
    out of access logs.
    """
    from app.domains.trip.navigation import road_leg, stop_lonlat
    from app.dto.workflow_execution import NavigationLegParams

    params = NavigationLegParams(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        workflow_exe = uow.workflow_execution_repository.find_one(uuid=uuid, is_deleted=False)
        if not workflow_exe:
            raise NotFoundError(f"workflow_exe not found with uuid: {uuid}")
        _assert_execution_access(uow, workflow_exe)
        destination = stop_lonlat(workflow_exe, params.task_execution_uuid)
    # outside the unit of work on purpose: a slow router must not hold a
    # database connection while the driver waits
    return jsonify(road_leg((params.longitude, params.latitude), destination)), 200


@workflow_execution_blueprint.route("/<string:uuid>/skip-and-finish", methods=["POST"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value)
def skip_and_finish(uuid: str):
    """Finish a trip whose stop list was not worked through: every stop not
    yet visited is cancelled, the trip is finished as the finish step would
    finish it, and the run is completed. See app/domains/trip/skip_and_finish.py."""
    from app.domains.trip.skip_and_finish import skip_and_finish_trip
    from app.dto.workflow_execution import SkipAndFinishParams

    params = SkipAndFinishParams(**(request.get_json(silent=True) or {}))
    with SqlAlchemyUnitOfWork() as uow:
        workflow_exe = uow.workflow_execution_repository.find_one(uuid=uuid, is_deleted=False)
        if not workflow_exe:
            raise NotFoundError(f"workflow_exe not found with uuid: {uuid}")
        # before reading anything else off the run: a double tap, or the driver
        # and the office at once, would otherwise both see it in progress and
        # both finish it — the second waits here, then reads it completed. The
        # other mid-trip writers take the same lock, so a stop being added or
        # completed meanwhile is applied either wholly before this or not at all.
        lock_run(uow, workflow_exe)
        _assert_execution_access(uow, workflow_exe)

        result = skip_and_finish_trip(
            uow=uow,
            workflow_exe=workflow_exe,
            completed_by_uuid=get_jwt_identity(),
            notes=params.notes,
        )
        uow.commit()
    return jsonify(result), 200

@workflow_execution_blueprint.route("/<string:uuid>/remove-stop", methods=["POST"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value)
def remove_stop(uuid: str):
    """Take an upcoming or current stop off a trip under way, optionally tagging
    its customer skip_distribution. See app/domains/trip/remove_stop.py."""
    from app.domains.trip.remove_stop import remove_trip_stop
    from app.dto.workflow_execution import RemoveStopParams

    params = RemoveStopParams(**(request.get_json(silent=True) or {}))
    with SqlAlchemyUnitOfWork() as uow:
        workflow_exe = uow.workflow_execution_repository.find_one(uuid=uuid, is_deleted=False)
        if not workflow_exe:
            raise NotFoundError(f"workflow_exe not found with uuid: {uuid}")
        # rewires the stop chain, so it must not interleave with another writer
        # of this run (app/domains/workflow_execution/run_lock.py)
        lock_run(uow, workflow_exe)
        _assert_execution_access(uow, workflow_exe)

        result = remove_trip_stop(
            uow=uow,
            workflow_exe=workflow_exe,
            task_execution_uuid=params.task_execution_uuid,
            skip_customer=params.skip_customer,
            removed_by_uuid=get_jwt_identity(),
        )
        uow.commit()
    return jsonify(result), 200

# # Route to update a Workflow
# @workflow_execution_blueprint.route("/<string:uuid>", methods=["PUT"])
# @jwt_required()
# @scopes_required(
#     PermissionScope.ADMIN.value,
#     PermissionScope.SUPER_ADMIN.value,
#     PermissionScope.OPERATION_MANAGER.value,
# )
# def update_workflow(uuid: str):
#     payload = WorkflowUpdate(**request.json)
#     with SqlAlchemyUnitOfWork() as uow:
#         dto = WorkflowDomain.update_workflow(uow=uow, uuid=uuid, payload=payload)
#         uow.commit()
#
#     return jsonify(dto.model_dump(mode="json")), 200
#
# # Route to delete a Workflow
# @workflow_execution_blueprint.route("/<string:uuid>", methods=["DELETE"])
# @jwt_required()
# @scopes_required(
#     PermissionScope.ADMIN.value,
#     PermissionScope.SUPER_ADMIN.value,
# )
# def delete_workflow(uuid: str):
#     with SqlAlchemyUnitOfWork() as uow:
#         dto = WorkflowDomain.delete_workflow(uow=uow, uuid=uuid)
#         uow.commit()
#     return jsonify(dto.model_dump(mode="json")), 200

# # Route to list workflows with pagination and search
@workflow_execution_blueprint.route("/", methods=["GET"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.ACCOUNTANT.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value,
)
def list_workflow_executions():
    data=request.args.to_dict()
    if "tags" in data and not isinstance(data["tags"], list):
        data["tags"] = data["tags"].split(",")
    params = WorkflowExecutionListParams(**data)
    filters = []
    if params.uuid:
        filters.append(WorkflowExecutionModel.uuid == params.uuid)
    if params.workflow_uuid:
        filters.append(WorkflowExecutionModel.workflow_uuid == params.workflow_uuid)
    if params.status:
        filters.append(WorkflowExecutionModel.status == params.status.value)
    if params.name:
        filters.append(WorkflowExecutionModel.name.ilike(f"%{params.name}%"))
    if params.tags:
        if not isinstance(params.tags, list):
            raise BadRequestError("Tags must be a list")
        tag_vals = [tag.value for tag in params.tags]
        filters.append(WorkflowExecutionModel.tags.overlap(tag_vals))
    if params.start_time:
        filters.append(WorkflowExecutionModel.start_time >= params.start_time)
    if params.end_time:
        filters.append(WorkflowExecutionModel.start_time <= params.end_time)
    from sqlalchemy import or_, select
    from models.common import TaskExecution as TaskExecutionModel
    from models.common import Task as TaskModel

    def owned_or_assigned_filter(user):
        """Executions created by `user` OR whose start_trip setup assigns them
        (result.assigned_user_uuid stores a username; also match uuid)."""
        values = [user.uuid, user.username]
        assigned_exists = (
            select(TaskExecutionModel.uuid)
            .join(TaskModel, TaskModel.uuid == TaskExecutionModel.task_uuid)
            .where(
                TaskExecutionModel.workflow_execution_uuid == WorkflowExecutionModel.uuid,
                TaskExecutionModel.account_uuid == WorkflowExecutionModel.account_uuid,
                TaskModel.operator == "start_trip_operator",
                TaskExecutionModel.result["assigned_user_uuid"].astext.in_(values),
            )
            .exists()
        )
        return or_(WorkflowExecutionModel.created_by_uuid == user.uuid, assigned_exists)

    with SqlAlchemyUnitOfWork() as uow:
        current_uuid = get_jwt_identity()
        current_user = uow.user_repository.find_one(uuid=current_uuid, is_deleted=False)
        is_admin = bool(current_user and current_user.is_admin)

        if not is_admin:
            # non-admins can ONLY ever see their own trips — enforced server-side
            # regardless of the `mine`/`assigned_user_uuid` params they send.
            if current_user:
                filters.append(owned_or_assigned_filter(current_user))
            else:
                filters.append(WorkflowExecutionModel.created_by_uuid == current_uuid)
        else:
            # admins see everything, but may narrow to a specific user (by the
            # assigned_user_uuid filter) or to just their own (mine=true).
            target = None
            if params.assigned_user_uuid:
                target = (
                    uow.user_repository.find_one(uuid=params.assigned_user_uuid, is_deleted=False)
                    or uow.user_repository.find_one(username=params.assigned_user_uuid, is_deleted=False)
                )
                if not target:
                    # requested a specific user that doesn't exist → return nothing
                    filters.append(WorkflowExecutionModel.uuid == "__no_such_user__")
            elif params.mine:
                target = current_user
            if target:
                filters.append(owned_or_assigned_filter(target))

        filters.append(WorkflowExecutionModel.is_deleted.is_(False))
        page = uow.workflow_execution_repository.find_all_by_filters_paginated(
            filters=filters,
            page=params.page,
            per_page=params.per_page
        )
        items = []
        for workflow_exe in page.items:
            read = WorkflowExecutionRead.from_orm(workflow_exe)
            read.trip_name = _trip_name_for(workflow_exe)
            items.append(read.model_dump(mode="json"))
        result = WorkflowExecutionPage(
            workflow_executions=items,
            total_count=page.total,
            page=page.page,
            per_page=page.per_page,
            pages=page.pages
        ).model_dump(mode="json")

    return jsonify(result), 200


@workflow_execution_blueprint.route("/cancel/<string:uuid>", methods=["POST"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.ACCOUNTANT.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value)
def cancel_workflow_execution(uuid: str):
    """
    Cancel a workflow execution by UUID.
    """
    with SqlAlchemyUnitOfWork() as uow:
        dto = WorkflowExecutionDomain.cancel_workflow_execution(uow=uow, uuid=uuid)
        uow.commit()
    return jsonify(dto.model_dump(mode="json")), 200

@workflow_execution_blueprint.route("/status", methods=["GET"])
def list_workflow_status():
    """
    List all workflow types (this is an example of how you might return an enum or list).
    """

    values = [cat.value for cat in WorkflowStatus]
    return jsonify(values), 200


@workflow_execution_blueprint.route("/<string:uuid>", methods=["DELETE"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
)
def delete_workflow_execution(uuid: str):
    """Soft-delete a workflow execution (admins only). An active execution is
    cancelled first (trips, stops and task executions included) so the deleted
    execution is inert, not just hidden. Its trips are soft-deleted with it."""
    from app.domains.trip.domain import TripDomain
    from app.dto.trip import TripStatus

    with SqlAlchemyUnitOfWork() as uow:
        workflow_exe = uow.workflow_execution_repository.find_one(uuid=uuid, is_deleted=False)
        if not workflow_exe:
            raise NotFoundError(f"workflow_exe not found with uuid: {uuid}")

        if workflow_exe.status not in (
            WorkflowStatus.COMPLETED.value, WorkflowStatus.CANCELLED.value, WorkflowStatus.FAILED.value
        ):
            WorkflowExecutionDomain.cancel_workflow_execution(uow=uow, uuid=uuid)

        workflow_exe.is_deleted = True
        uow.workflow_execution_repository.save(model=workflow_exe, commit=False)
        for trip in workflow_exe.trips or []:
            if trip.status not in (TripStatus.COMPLETED.value, TripStatus.CANCELLED.value):
                TripDomain.cancel_trip(uow=uow, uuid=trip.uuid)
            trip.is_deleted = True
            uow.trip_repository.save(model=trip, commit=False)
        uow.commit()
    return jsonify({"uuid": uuid, "is_deleted": True}), 200
