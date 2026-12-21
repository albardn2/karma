# app/entrypoint/routes/trip/routes.py
from app.utils.time_utils import utc_iso
from flask import Blueprint, g, request, jsonify
from sqlalchemy import func
from shapely import wkt as shapely_wkt
from app.adapters.repositories.trip_repository import TRIP_SERIALIZATION_LOADERS
from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.entrypoint.routes.common.errors import ApiError, BadRequestError, NotFoundError
from app.dto.trip import (
    TripCreate,
    TripRead,
    TripUpdate,
    TripListParams,
    TripPage,
    TripSummaryParams,
    TripFilterOptions,
)
from models.common import (
    Customer as CustomerModel,
    CustomerOrder as CustomerOrderModel,
    CustomerTagEvent as CustomerTagEventModel,
    TaskExecution as TaskExecutionModel,
    Trip as TripModel,
    TripStop as TripStopModel,
)
from app.dto.trip import TripStatus
from app.dto.workflow_execution import WorkflowStatus
from app.domains.customer.auto_tags import INTEREST_KEY, SALE_KEY
from app.domains.trip.domain import TripDomain
from app.domains.trip.tag_funnels import COUNTED_STOP_STATUSES, build_trip_payload, trip_window
from app.dto.trip_stop import TripStopStatus
from app.domains.trip.list_filters import (
    assigned_to_clause,
    assignee_options,
    resolve_assignee_filter_user,
    vehicle_options,
)
from app.domains.trip.visibility import assert_trip_visible, visible_trip_filters

from app.dto.auth import PermissionScope
from app.entrypoint.routes.common.auth import scopes_required, add_logged_user_to_payload
from flask_jwt_extended import get_jwt_identity, jwt_required
from app.entrypoint.routes.trip import trip_blueprint


@trip_blueprint.route("/", methods=["POST"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value,
)
def create_trip():
    current_user_uuid = get_jwt_identity()
    payload = TripCreate(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        add_logged_user_to_payload(uow=uow, user_uuid=current_user_uuid, payload=payload)
        dto = TripDomain.create_trip(uow=uow, payload=payload)
        uow.commit()
    return jsonify(dto.model_dump(mode="json")), 201


@trip_blueprint.route("/<string:uuid>", methods=["GET"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value,
)
def get_trip(uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        assert_trip_visible(uow, uuid)
        m = uow.trip_repository.find_one(uuid=uuid, is_deleted=False)
        if not m:
            raise NotFoundError("Trip not found")
        dto = TripRead.from_orm(m)
        dto.assigned_username = _assigned_username_for_wfe(uow, m.workflow_execution_uuid)
        dto.audited_by_username = _username_for_uuid(uow, m.audited_by_uuid)
        dto = dto.model_dump(mode="json")
    return jsonify(dto), 200


def _username_for_uuid(uow, user_uuid):
    """Display name for an auditor. Account-scoped: a uuid from another tenant
    resolves to nothing rather than leaking a name."""
    if not user_uuid:
        return None
    from models.common import User as UserModel
    row = (
        uow.session.query(UserModel.username)
        .filter(
            UserModel.uuid == user_uuid,
            UserModel.account_uuid == uow.account_uuid,
        )
        .first()
    )
    return row[0] if row else None


# An audit is a supervisory sign-off on a finished trip's money and stock, so
# the person who ran the trip should not be the person who signs it off.
#
# That intent CANNOT be expressed with `scopes_required` here. Two reasons, both
# load bearing:
#   - The ACL gate in before_request keys on (blueprint, METHOD), not on the
#     route. Everything under this blueprint with POST needs `trip: create`,
#     which drivers and salespeople already hold, so a decorator listing only
#     supervisory roles would be decorative for them.
#   - `scopes_required` returns the handler for any fine-grained user whenever
#     the required scopes are not a subset of the admin scopes, so it cannot
#     narrow a route to "these non-admin roles".
# So the role check lives in the handler, where it actually holds.
#
# Un-audit is a POST, not a DELETE, for the same (blueprint, method) reason:
# as a DELETE it would demand `trip: delete`, which an operation manager does
# not have — they could sign a trip off and then never take it back.
# Operation manager only, beside the admins. An accountant is arguably the right
# person to audit, but they cannot be listed here: the ACL gate would refuse them
# first because the default accountant preset has no `trip` grant at all, and
# claiming the capability anyway is what made scripts/parity_check.py report two
# LOST routes. Adding them needs both a `trip` grant and an entry here — see
# DEFERRED.md.
AUDITOR_SCOPES = frozenset({
    PermissionScope.OPERATION_MANAGER.value,
})


def _require_auditor():
    """Admins always; otherwise the caller must hold a supervisory role.

    NOTE: an accountant also needs a `trip` endpoint grant to get this far, and
    the default accountant preset has none — see the note in DEFERRED.md.
    """
    if getattr(g, "is_admin", False):
        return
    scopes = set(getattr(g, "user_scopes", set()) or set())
    if scopes & {PermissionScope.SUPER_ADMIN.value, PermissionScope.ADMIN.value}:
        return
    if scopes & AUDITOR_SCOPES:
        return
    raise ApiError(
        "Only a supervisor can audit a trip — the person who ran it cannot "
        "sign it off",
        status_code=403,
    )


def _require_trip_editor():
    """Admins and operation managers only; field roles never edit a trip directly."""
    if getattr(g, "is_admin", False):
        return
    scopes = set(getattr(g, "user_scopes", set()) or set())
    if scopes & {PermissionScope.SUPER_ADMIN.value, PermissionScope.ADMIN.value, PermissionScope.OPERATION_MANAGER.value}:
        return
    raise ApiError("Only an admin or operation manager can edit a trip.", status_code=403)


@trip_blueprint.route("/<string:uuid>/audit", methods=["POST"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
)
def audit_trip(uuid: str):
    """Mark a trip as audited. Idempotent — re-marking keeps the first sign-off."""
    _require_auditor()
    current_uuid = get_jwt_identity()
    with SqlAlchemyUnitOfWork() as uow:
        assert_trip_visible(uow, uuid)
        dto = TripDomain.set_audited(
            uow=uow, uuid=uuid, audited=True, audited_by_uuid=current_uuid
        )
        dto.audited_by_username = _username_for_uuid(uow, dto.audited_by_uuid)
        result = dto.model_dump(mode="json")
        uow.commit()
    return jsonify(result), 200


@trip_blueprint.route("/<string:uuid>/unaudit", methods=["POST"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
)
def unaudit_trip(uuid: str):
    """Take a sign-off back, clearing who and when together."""
    _require_auditor()
    with SqlAlchemyUnitOfWork() as uow:
        assert_trip_visible(uow, uuid)
        dto = TripDomain.set_audited(uow=uow, uuid=uuid, audited=False)
        result = dto.model_dump(mode="json")
        uow.commit()
    return jsonify(result), 200


@trip_blueprint.route("/summary", methods=["GET"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value,
)
def summarize_trips():
    """Cash and stock rolled up over several selected trips.

    A GET, and open to everyone who can read a trip, because that is what it is:
    every figure here is already visible on each trip's own page — this only adds
    them up. Registered before the `/<uuid>` rule is irrelevant to Werkzeug
    (static rules outrank converters either way), but `summary` is not a uuid, so
    the two cannot collide.
    """
    params = TripSummaryParams(**request.args)
    with SqlAlchemyUnitOfWork() as uow:
        dto = TripDomain.summarize(
            uow=uow, trip_uuids=params.trip_uuids, limits=visible_trip_filters(uow)
        )
    return jsonify(dto.model_dump(mode="json")), 200


@trip_blueprint.route("/filter-options", methods=["GET"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value,
)
def get_trip_filter_options():
    """The choices for the trip list's "assigned to" and vehicle dropdowns.

    Same audience as the list itself, and nothing in it is new to them: every
    assignee and plate here is already printed on some row of that list. The
    user list is admin-only, so it could not have fed the dropdown for the other
    roles. Like `/summary`, a static rule, so it never collides with `/<uuid>`.
    """
    with SqlAlchemyUnitOfWork() as uow:
        limits = visible_trip_filters(uow)
        dto = TripFilterOptions(
            assignees=assignee_options(uow.session, uow.account_uuid, limits),
            vehicles=vehicle_options(uow.session, uow.account_uuid, limits),
        )
    return jsonify(dto.model_dump(mode="json")), 200


def _assigned_username_for_wfe(uow, wfe_uuid):
    """Resolve a workflow execution's assignee (stored on the start_trip task
    result as username-or-uuid) to a username; None when unassigned."""
    if not wfe_uuid:
        return None
    from models.common import (
        TaskExecution as TaskExecutionModel,
        Task as TaskModel,
        User as UserModel,
    )
    row = (
        uow.session.query(TaskExecutionModel.result["assigned_user_uuid"].astext)
        .join(TaskModel, TaskModel.uuid == TaskExecutionModel.task_uuid)
        .filter(
            TaskExecutionModel.workflow_execution_uuid == wfe_uuid,
            TaskExecutionModel.account_uuid == uow.account_uuid,
            TaskModel.operator == "start_trip_operator",
        )
        .first()
    )
    v = row[0] if row else None
    if not v:
        return None
    u = (
        uow.session.query(UserModel.username)
        .filter(
            (UserModel.uuid == v) | (UserModel.username == v),
            UserModel.account_uuid == uow.account_uuid,
        )
        .first()
    )
    return u[0] if u else v
#
#
@trip_blueprint.route("/<string:uuid>/activity", methods=["GET"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value,
)
def get_trip_activity(uuid: str):
    """Stops, orders, fulfillments (vehicle sales) and payments at this trip's stops,
    plus debt_collected: the payments for orders NOT sold on this trip."""
    from app.utils.geom_utils import wkt_or_wkb_to_lat_lon

    with SqlAlchemyUnitOfWork() as uow:
        assert_trip_visible(uow, uuid)
        trip = uow.trip_repository.find_one(uuid=uuid, is_deleted=False)
        if not trip:
            raise NotFoundError("Trip not found")

        def customer_name(customer):
            if not customer:
                return None
            return customer.company_name or customer.full_name

        material_names: dict = {}
        def material_name(material_uuid):
            if material_uuid not in material_names:
                mat = uow.material_repository.find_one(uuid=material_uuid)
                material_names[material_uuid] = mat.name if mat else material_uuid
            return material_names[material_uuid]

        stops = []
        for stop in trip.stops:
            task_exe = (
                uow.task_execution_repository.find_one(uuid=stop.task_execution_uuid)
                if stop.task_execution_uuid else None
            )
            try:
                latlon = wkt_or_wkb_to_lat_lon(stop.coordinates)
            except Exception:
                latlon = None
            stops.append({
                "uuid": stop.uuid,
                "index": stop.index,
                "customer_uuid": stop.customer_uuid,
                "customer_name": customer_name(stop.customer),
                # a stop removed from the trip is cancelled while its task is
                # skipped; "skipped" here would read as a visit with a skipped outcome
                "status": (
                    stop.status if stop.status == TripStopStatus.CANCELLED.value or not task_exe
                    else task_exe.status
                ),
                "outcome": stop.outcome,
                "notes": stop.notes,
                "coordinates": latlon,  # "lat,lon"
                "created_at": utc_iso(stop.created_at),
                "completed_at": utc_iso(task_exe.end_time) if task_exe else None,
            })
        stops.sort(key=lambda s: (s["index"] is None, s["index"], s["created_at"] or ""))

        orders, fulfillments, payments, debt_collected = [], [], [], []
        # the same split as the Expected Cash card's "Debt collected" line
        stop_uuids = trip.stop_uuid_set()
        delivered_order_uuids = trip.delivered_order_uuid_set()
        for stop in trip.stops:
            for o in stop.customer_orders:
                if o.is_deleted:
                    continue
                items = []
                for item in o.customer_order_items:
                    if item.is_deleted:
                        continue
                    price = item.invoice_item.price_per_unit if item.invoice_item else None
                    items.append({
                        "material_name": material_name(item.material_uuid),
                        "quantity": item.quantity,
                        "price_per_unit": price,
                        "amount": (item.quantity or 0) * price if price is not None else None,
                    })
                orders.append({
                    "uuid": o.uuid,
                    "created_at": utc_iso(o.created_at),
                    "customer_name": customer_name(o.customer),
                    "total": o.total_adjusted_amount,
                    "amount_due": o.net_amount_due,
                    "amount_paid": o.net_amount_paid,
                    "currency": o.currency,
                    "is_paid": o.is_paid,
                    "is_fulfilled": o.is_fulfilled,
                    "items": items,
                })
            # what each line actually delivered off the van: its 'sale' plus any
            # compensating 'adjustment' a later quantity edit posted for it
            # (both tagged to this stop). Reporting the sale alone shows the
            # ORIGINAL quantity and contradicts the Orders tab on this screen.
            delivered: dict = {}
            for ev in stop.vehicle_inventory_events:
                if ev.is_deleted:
                    continue
                is_sale = ev.event_type == "sale"
                if not is_sale and not (
                    ev.event_type == "adjustment" and ev.customer_order_item_uuid
                ):
                    continue
                item = ev.customer_order_item
                order = item.customer_order if item else None
                # legacy voids: the order was deleted without cascading — its
                # leftover sale events must not count as trip activity
                if (item and item.is_deleted) or (order and order.is_deleted):
                    continue
                key = ev.customer_order_item_uuid or ev.uuid
                row = delivered.get(key)
                if row is None:
                    row = delivered[key] = {
                        "created_at": None,
                        "material_name": material_name(ev.material_uuid),
                        "quantity": 0,
                        "customer_name": customer_name(order.customer) if order else None,
                        "customer_order_uuid": order.uuid if order else None,
                    }
                # the row keeps the SALE's timestamp — that is when it was
                # delivered; an edit later does not move it on the timeline
                if is_sale or row["created_at"] is None:
                    row["created_at"] = utc_iso(ev.created_at)
                row["quantity"] -= ev.quantity  # negative deltas; report the positive net
            fulfillments.extend(r for r in delivered.values() if r["quantity"] > 0)
            for p in stop.payments:
                if p.is_deleted:
                    continue
                inv = p.invoice
                order = inv.customer_order if inv else None
                if (inv and inv.is_deleted) or (order and order.is_deleted):
                    continue
                is_debt = not TripModel.pays_order_sold_on_trip(
                    order, stop_uuids, delivered_order_uuids
                )
                payments.append({
                    "created_at": utc_iso(p.created_at),
                    "amount": p.amount,
                    "currency": p.currency,
                    "customer_name": customer_name(order.customer) if order else None,
                    "customer_order_uuid": order.uuid if order else None,
                    "is_debt": is_debt,
                })
                if is_debt:
                    # A payment that pays no order (a debit note, say) still has
                    # a customer: the one whose stop it was collected at.
                    debt_collected.append({
                        "created_at": utc_iso(p.created_at),
                        "amount": p.amount,
                        "currency": p.currency,
                        "customer_name": customer_name(order.customer if order else stop.customer),
                        "customer_order_uuid": order.uuid if order else None,
                        # when the debt was run up: the order being paid off
                        "order_created_at": (
                            utc_iso(order.created_at) if order else None
                        ),
                    })

        newest_first = lambda rows: sorted(rows, key=lambda r: r["created_at"] or "", reverse=True)
        result = {
            "stops": stops,
            "orders": newest_first(orders),
            "fulfillments": newest_first(fulfillments),
            "payments": newest_first(payments),
            "debt_collected": newest_first(debt_collected),
        }
    return jsonify(result), 200
#
#
@trip_blueprint.route("/<string:uuid>", methods=["PUT"])
@jwt_required()
# office roles only: drivers and sales change a trip through its stops and the
# finish flow, never by editing it
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
)
def update_trip(uuid: str):
    # also checked here, not only by the decorator: a per-user permission set or a
    # platform role override can grant trip:update to a field role, and the
    # decorator waves any such grant through
    _require_trip_editor()
    payload = TripUpdate(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        assert_trip_visible(uow, uuid)
        dto = TripDomain.update_trip(uow=uow, uuid=uuid, payload=payload)
        uow.commit()
    return jsonify(dto.model_dump(mode="json")), 200


@trip_blueprint.route("/", methods=["GET"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value,
)
def list_trips():
    params = TripListParams(**request.args)
    filters = []
    if params.uuid:
        filters.append(TripModel.uuid == params.uuid)
    if params.created_by_uuid:
        filters.append(TripModel.created_by_uuid == params.created_by_uuid)
    if params.vehicle_uuid:
        filters.append(TripModel.vehicle_uuid == params.vehicle_uuid)
    if params.service_area_uuid:
        # A trip does not store service-area uuids. It stores service_area_names, a
        # varchar[] snapshot of the areas it covered, so `TripModel.service_area_uuid`
        # was an AttributeError for every request that passed this param — valid uuid
        # or not. Resolve the uuid to its name and match against that array instead,
        # which is what the filter was always meant to express.
        with SqlAlchemyUnitOfWork() as uow:
            area = uow.service_area_repository.find_one(
                uuid=params.service_area_uuid, is_deleted=False
            )
            if not area:
                raise NotFoundError("ServiceArea not found")
            # read the name while the session is still open — the instance detaches
            # when this block exits and touching it afterwards is a DetachedInstanceError
            area_name = area.name
        filters.append(TripModel.service_area_names.any(area_name))
    if params.workflow_execution_uuid:
        filters.append(TripModel.workflow_execution_uuid == params.workflow_execution_uuid)
    if params.status:
        filters.append(TripModel.status.ilike(f"%{params.status}%"))
    if params.is_audited is not None:
        # is_audited is a hybrid over audited_at, so this filters in SQL
        filters.append(TripModel.audited_at.isnot(None) if params.is_audited
                       else TripModel.audited_at.is_(None))
    if params.intersects_area:
        # Trip has no `geometry` column; the polygon it covered is `distribution_area`.
        # As with service_area_uuid, this raised AttributeError on every use.
        # Parse the WKT first: an invalid one otherwise fails inside the query as a
        # psycopg2 geometry parse error and is served as a 500 rather than a 400.
        try:
            shapely_wkt.loads(params.intersects_area)
        except Exception as e:
            raise BadRequestError(f"Invalid intersects_area polygon: {e}")
        geom_expr = func.ST_GeomFromText(params.intersects_area, 4326)
        filters.append(TripModel.distribution_area.isnot(None))
        filters.append(func.ST_Intersects(TripModel.distribution_area, geom_expr))

    filters.append(TripModel.is_deleted.is_(False))

    with SqlAlchemyUnitOfWork() as uow:
        if params.assigned_user_uuid:
            # resolved in this account first: an unknown value matches nothing
            # instead of being dropped and returning every trip
            assignee = resolve_assignee_filter_user(
                uow.session, uow.account_uuid, params.assigned_user_uuid
            )
            filters.append(assigned_to_clause(assignee))
        filters.extend(visible_trip_filters(uow))

        page = uow.trip_repository.find_all_by_filters_paginated(
            filters=filters,
            page=params.page,
            per_page=params.per_page,
            # TripRead's derived cash/stock fields walk stops -> payments and
            # stops -> inventory events while serializing. Without these the
            # page costs ~9 queries PER TRIP; with them it is a fixed handful.
            options=TRIP_SERIALIZATION_LOADERS,
        )

        # batch-resolve each trip's assignee (start_trip result, stored as
        # username or uuid) — two queries for the whole page, no N+1
        from models.common import (
            TaskExecution as TaskExecutionModel,
            Task as TaskModel,
            User as UserModel,
        )
        wfe_uuids = [t.workflow_execution_uuid for t in page.items if t.workflow_execution_uuid]
        assigned_by_wfe: dict = {}
        if wfe_uuids:
            rows = (
                uow.session.query(
                    TaskExecutionModel.workflow_execution_uuid,
                    TaskExecutionModel.result["assigned_user_uuid"].astext,
                )
                .join(TaskModel, TaskModel.uuid == TaskExecutionModel.task_uuid)
                .filter(
                    TaskExecutionModel.workflow_execution_uuid.in_(wfe_uuids),
                    TaskExecutionModel.account_uuid == uow.account_uuid,
                    TaskModel.operator == "start_trip_operator",
                )
                .all()
            )
            values = {v for _, v in rows if v}
            users = (
                uow.session.query(UserModel.uuid, UserModel.username)
                .filter(
                    UserModel.uuid.in_(values) | UserModel.username.in_(values),
                    UserModel.account_uuid == uow.account_uuid,
                )
                .all()
            ) if values else []
            uuid_to_name = {u[0]: u[1] for u in users}
            usernames = {u[1] for u in users}
            for wfe_uuid, v in rows:
                if not v:
                    continue
                assigned_by_wfe[wfe_uuid] = uuid_to_name.get(v) or (v if v in usernames else v)

        # one extra query for the whole page, not one per trip
        auditor_uuids = {m.audited_by_uuid for m in page.items if m.audited_by_uuid}
        auditor_names = dict(
            uow.session.query(UserModel.uuid, UserModel.username)
            .filter(
                UserModel.uuid.in_(auditor_uuids),
                UserModel.account_uuid == uow.account_uuid,
            )
            .all()
        ) if auditor_uuids else {}

        items = []
        for m in page.items:
            dto = TripRead.from_orm(m)
            dto.assigned_username = assigned_by_wfe.get(m.workflow_execution_uuid)
            dto.audited_by_username = auditor_names.get(m.audited_by_uuid)
            items.append(dto.model_dump(mode="json"))
        result = TripPage(
            items=items,
            total_count=page.total,
            page=page.page,
            per_page=page.per_page,
            pages=page.pages,
        ).model_dump(mode="json")
    return jsonify(result), 200


@trip_blueprint.route("/<string:uuid>", methods=["DELETE"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
)
def delete_trip(uuid: str):
    """Soft-delete a trip (admins only). An active trip is cancelled first
    (stops + task executions included) so the deleted trip is inert, not just
    hidden. The paired workflow execution is soft-deleted with it — unless it
    still has other live trips."""
    from app.domains.workflow_execution.domain import WorkflowExecutionDomain
    from app.dto.trip import TripStatus
    from app.dto.workflow_execution import WorkflowStatus

    with SqlAlchemyUnitOfWork() as uow:
        trip = uow.trip_repository.find_one(uuid=uuid, is_deleted=False)
        if not trip:
            raise NotFoundError("Trip not found")

        wfe = (
            uow.workflow_execution_repository.find_one(uuid=trip.workflow_execution_uuid)
            if trip.workflow_execution_uuid else None
        )
        # cancel anything still running so nothing keeps writing to a deleted trip
        if wfe and wfe.status not in (
            WorkflowStatus.COMPLETED.value, WorkflowStatus.CANCELLED.value, WorkflowStatus.FAILED.value
        ):
            WorkflowExecutionDomain.cancel_workflow_execution(uow=uow, uuid=wfe.uuid)
        if trip.status not in (TripStatus.COMPLETED.value, TripStatus.CANCELLED.value):
            TripDomain.cancel_trip(uow=uow, uuid=trip.uuid)

        trip.is_deleted = True
        uow.trip_repository.save(model=trip, commit=False)
        if wfe:
            live_siblings = [
                t for t in (wfe.trips or []) if t.uuid != trip.uuid and not t.is_deleted
            ]
            if not live_siblings:
                wfe.is_deleted = True
                uow.workflow_execution_repository.save(model=wfe, commit=False)
        uow.commit()
    return jsonify({"uuid": uuid, "is_deleted": True}), 200


# ---------------------------------------------------------------------------
# The sales & interest funnels for ONE trip: the customers its worked stops
# reached, and how the trip's window moved them. Who counts and which window
# are decided (and tested) in app/domains/trip/tag_funnels.py; the arithmetic
# is the company-wide dashboard's. On the trip blueprint, not the dashboard
# one, so it is gated by `trip: read` like the rest of the trip page — drivers
# and sales see their own trip's funnel without the dashboard module.


@trip_blueprint.route("/<string:uuid>/tag-funnels", methods=["GET"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value,
)
def get_trip_tag_funnels(uuid: str):
    from datetime import datetime

    with SqlAlchemyUnitOfWork() as uow:
        assert_trip_visible(uow, uuid)
        trip = uow.trip_repository.find_one(uuid=uuid, is_deleted=False)
        if not trip:
            raise NotFoundError("Trip not found")
        s = uow.session

        last_activity_at = None
        if trip.status == TripStatus.CANCELLED.value or (
            trip.status == TripStatus.COMPLETED.value and trip.end_time is None
        ):
            # when the trip last DID something: a worked stop actually
            # completed, or an order taken at one of its stops. Not any stop
            # task's end_time — cancelling stamps one on every stop nobody
            # reached. Both reach the stops through trip_stop.trip_uuid of a
            # trip already resolved in this tenant.
            last_stop = (
                s.query(func.max(TaskExecutionModel.end_time))
                .join(TripStopModel, TripStopModel.task_execution_uuid == TaskExecutionModel.uuid)
                .filter(
                    TripStopModel.trip_uuid == trip.uuid,
                    TripStopModel.status.in_(COUNTED_STOP_STATUSES),
                    TaskExecutionModel.status == WorkflowStatus.COMPLETED.value,
                )
                .scalar()
            )
            last_order = (
                s.query(func.max(CustomerOrderModel.created_at))
                .join(TripStopModel, CustomerOrderModel.trip_stop_uuid == TripStopModel.uuid)
                .filter(TripStopModel.trip_uuid == trip.uuid, CustomerOrderModel.is_deleted.is_(False))
                .scalar()
            )
            seen = [t for t in (last_stop, last_order) if t is not None]
            last_activity_at = max(seen) if seen else None
        start, end, is_open, estimated = trip_window(
            start_time=trip.start_time, end_time=trip.end_time,
            created_at=trip.created_at, now=datetime.utcnow(),
            status=trip.status, last_activity_at=last_activity_at,
        )
        # raw queries: the repository chokepoint can't express these, so the
        # tenant filter is spelled out on every one
        worked = (
            s.query(TripStopModel.customer_uuid)
            .filter(
                TripStopModel.trip_uuid == trip.uuid,
                TripStopModel.customer_uuid.isnot(None),
                TripStopModel.status.in_(COUNTED_STOP_STATUSES),
            )
            .all()
        )
        stop_customers = {c for (c,) in worked}
        live = (
            CustomerModel.account_uuid == uow.account_uuid,
            CustomerModel.is_deleted.is_(False),
            CustomerModel.uuid.in_(stop_customers),
        )
        # a trip reaches dozens of customers, not thousands: fetch them all
        rows = (
            s.query(CustomerModel.uuid, CustomerModel.tags, CustomerModel.created_at)
            .filter(*live)
            .all()
        ) if stop_customers else []
        customers = [uuid_ for uuid_, _, _ in rows]
        tag_lists = [tags for _, tags, _ in rows]
        created = sum(1 for _, _, c in rows if c is not None and start <= c < end)
        created_after = sum(1 for _, _, c in rows if c is not None and c >= end)

        E = CustomerTagEventModel

        def moves_between(lo, hi=None):
            if not customers:
                return []
            q = s.query(E.key, E.old_value, E.new_value, func.count(E.uuid)).filter(
                E.account_uuid == uow.account_uuid,
                E.customer_uuid.in_(customers),
                E.key.in_([SALE_KEY, INTEREST_KEY]),
                E.created_at >= lo,
            )
            if hi is not None:
                q = q.filter(E.created_at < hi)
            return q.group_by(E.key, E.old_value, E.new_value).all()

        moves = moves_between(start, end)
        # a finished trip: what happened to these customers since turns
        # today's counts into the counts when it ended
        moves_after = [] if is_open else moves_between(end)
        history_from = (
            s.query(func.min(E.created_at)).filter(E.account_uuid == uow.account_uuid).scalar()
        )

    counted = set(customers)
    return jsonify(build_trip_payload(
        trip_uuid=uuid, start=start, end=end, is_open=is_open, history_from=history_from,
        # worked stops whose customer still exists, revisits included
        stops=sum(1 for (c,) in worked if c in counted), total=len(customers), tag_lists=tag_lists,
        moves=moves, moves_after=moves_after,
        created=created, created_after=0 if is_open else created_after,
        estimated=estimated,
    )), 200


# Where the driver was at each stop's proof-of-visit moment. Admin-only, like
# the trip's location track it is built from (/location/trip/<uuid>): it is
# driver-monitoring data, and a driver who could read it could learn the
# thresholds to stay under.
@trip_blueprint.route("/<string:uuid>/location-checks", methods=["GET"])
@jwt_required()
@scopes_required(PermissionScope.ADMIN.value, PermissionScope.SUPER_ADMIN.value)
def get_trip_location_checks(uuid: str):
    from app.domains.trip.stop_insights import location_checks

    with SqlAlchemyUnitOfWork() as uow:
        trip = uow.trip_repository.find_one(uuid=uuid, is_deleted=False)
        if not trip:
            raise NotFoundError("Trip not found")
        return jsonify(location_checks(uow, trip)), 200


@trip_blueprint.route("/<string:uuid>/stop-timeline", methods=["GET"])
@jwt_required()
@scopes_required(
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.DRIVER.value,
    PermissionScope.SALES.value,
)
def get_trip_stop_timeline(uuid: str):
    from app.domains.trip.stop_insights import stop_timeline

    with SqlAlchemyUnitOfWork() as uow:
        assert_trip_visible(uow, uuid)
        trip = uow.trip_repository.find_one(uuid=uuid, is_deleted=False)
        if not trip:
            raise NotFoundError("Trip not found")
        return jsonify(stop_timeline(uow, trip)), 200
