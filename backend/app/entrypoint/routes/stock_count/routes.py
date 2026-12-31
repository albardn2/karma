"""Starting a stock count and entering quantities. Reviewing and posting live in
`stock_count_posting`: the people counting must not see the expected quantity."""
from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.stock_count.domain import StockCountDomain
from app.dto.auth import PermissionScope
from app.dto.stock_count import (
    CountEntries, StockCountCreate, StockCountListParams, StockCountPage, StockCountRead,
)
from app.entrypoint.routes.common.auth import add_logged_user_to_payload, scopes_required
from app.entrypoint.routes.stock_count import stock_count_blueprint
from models.common import StockCount

ROLES = (
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.ACCOUNTANT.value,
    PermissionScope.OPERATOR.value,
    PermissionScope.WAREHOUSE_KEEPER.value,
)


@stock_count_blueprint.route("/", methods=["POST"])
@jwt_required()
@scopes_required(*ROLES)
def create_stock_count():
    payload = StockCountCreate(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        add_logged_user_to_payload(uow=uow, user_uuid=get_jwt_identity(), payload=payload)
        count = StockCountDomain.create(uow, payload)
        result = StockCountDomain.detail(uow, count).model_dump(mode="json")
        uow.commit()
    return jsonify(result), 201


@stock_count_blueprint.route("/", methods=["GET"])
@jwt_required()
@scopes_required(*ROLES)
def list_stock_counts():
    params = StockCountListParams(**request.args)
    with SqlAlchemyUnitOfWork() as uow:
        q = uow.session.query(StockCount).filter(
            StockCount.account_uuid == uow.account_uuid, StockCount.is_deleted.is_(False))
        if params.status:
            q = q.filter(StockCount.status == params.status.value)
        if params.warehouse_uuid:
            q = q.filter(StockCount.warehouse_uuid == params.warehouse_uuid)
        total = q.count()
        rows = (q.order_by(StockCount.created_at.desc())
                .offset((params.page - 1) * params.per_page).limit(params.per_page).all())
        result = StockCountPage(
            stock_counts=[StockCountRead(**StockCountDomain.header(uow, c)) for c in rows],
            total_count=total, page=params.page, per_page=params.per_page,
            pages=-(-total // params.per_page),
        ).model_dump(mode="json")
    return jsonify(result), 200


@stock_count_blueprint.route("/open-orders", methods=["GET"])
@jwt_required()
@scopes_required(*ROLES)
def list_open_orders():
    """Orders not yet delivered or received in the books. Dates and numbers
    only: a warehouse keeper may not see customers."""
    with SqlAlchemyUnitOfWork() as uow:
        return jsonify(StockCountDomain.open_orders(uow)), 200


@stock_count_blueprint.route("/<string:uuid>", methods=["GET"])
@jwt_required()
@scopes_required(*ROLES)
def get_stock_count(uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        count = StockCountDomain.get(uow, uuid)
        return jsonify(StockCountDomain.detail(uow, count).model_dump(mode="json")), 200


@stock_count_blueprint.route("/<string:uuid>/lines", methods=["PUT"])
@jwt_required()
@scopes_required(*ROLES)
def enter_quantities(uuid: str):
    payload = CountEntries(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        count = StockCountDomain.enter(uow, uuid, payload.lines, get_jwt_identity())
        result = StockCountDomain.detail(uow, count).model_dump(mode="json")
        uow.commit()
    return jsonify(result), 200


@stock_count_blueprint.route("/<string:uuid>/cancel", methods=["PUT"])
@jwt_required()
@scopes_required(*ROLES)
def cancel_stock_count(uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        count = StockCountDomain.cancel(uow, uuid)
        result = StockCountDomain.detail(uow, count).model_dump(mode="json")
        uow.commit()
    return jsonify(result), 200
