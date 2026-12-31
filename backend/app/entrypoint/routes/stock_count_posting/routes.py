"""Reviewing, posting and reversing a stock count. Its own blueprint because the
permission check knows only (blueprint, method), and posting moves money while
counting does not."""
from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.stock_count.domain import StockCountDomain
from app.dto.auth import PermissionScope
from app.dto.common_enums import Currency
from app.dto.stock_count import ReviewEntries
from app.entrypoint.routes.common.auth import scopes_required
from app.entrypoint.routes.common.params import cost_currency_arg
from app.entrypoint.routes.stock_count_posting import stock_count_posting_blueprint

ROLES = (
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.ACCOUNTANT.value,
)


def _review(uow, count) -> dict:
    return StockCountDomain.review(uow, count, cost_currency_arg() or Currency.SYP).model_dump(mode="json")


@stock_count_posting_blueprint.route("/<string:uuid>", methods=["GET"])
@jwt_required()
@scopes_required(*ROLES)
def review_stock_count(uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        return jsonify(_review(uow, StockCountDomain.get(uow, uuid))), 200


@stock_count_posting_blueprint.route("/<string:uuid>/lines", methods=["PUT"])
@jwt_required()
@scopes_required(*ROLES)
def annotate_stock_count(uuid: str):
    payload = ReviewEntries(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        result = _review(uow, StockCountDomain.annotate(uow, uuid, payload.lines))
        uow.commit()
    return jsonify(result), 200


@stock_count_posting_blueprint.route("/<string:uuid>/post", methods=["POST"])
@jwt_required()
@scopes_required(*ROLES)
def post_stock_count(uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        result = _review(uow, StockCountDomain.post(uow, uuid, get_jwt_identity()))
        uow.commit()
    return jsonify(result), 200


@stock_count_posting_blueprint.route("/<string:uuid>/reverse", methods=["POST"])
@jwt_required()
@scopes_required(*ROLES)
def reverse_stock_count(uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        result = _review(uow, StockCountDomain.reverse(uow, uuid, get_jwt_identity()))
        uow.commit()
    return jsonify(result), 200
