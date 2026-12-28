"""Saved month-end balance sheets.

A resource of its own (not under /dashboard) so saving has its own create /
delete grants: the roles that read the balance sheet only hold `read` on the
dashboard resource. The balance-sheet report assignment is checked too, as for
the live report — a hidden menu entry is not access control.
"""
from flask import g, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.balance_sheet_snapshot.domain import BalanceSheetSnapshotDomain
from app.dto.auth import PermissionScope
from app.dto.balance_sheet_snapshot import BalanceSheetSnapshotCreate, BalanceSheetSnapshotListParams
from app.dto.common_enums import Currency
from app.entrypoint.routes.balance_sheet_snapshot import balance_sheet_snapshot_blueprint
from app.entrypoint.routes.common.auth import add_logged_user_to_payload, scopes_required
from app.entrypoint.routes.common.errors import ApiError, BadRequestError

_SCOPES = (
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.ACCOUNTANT.value,
)


def _require_balance_sheet() -> None:
    allowed = getattr(g, "user_dashboards", None)
    if allowed is not None and "balance-sheet" not in allowed:
        raise ApiError("The balance sheet is not assigned to your role", 403)


def _currency() -> Currency:
    raw = (request.args.get("target_currency") or "USD").strip().upper()
    try:
        return Currency(raw)
    except ValueError:
        raise BadRequestError("target_currency must be one of " + ", ".join(c.value for c in Currency))


@balance_sheet_snapshot_blueprint.route('/', methods=['POST'])
@jwt_required()
@scopes_required(*_SCOPES)
def save_snapshot():
    _require_balance_sheet()
    payload = BalanceSheetSnapshotCreate(**(request.json or {}))
    with SqlAlchemyUnitOfWork() as uow:
        add_logged_user_to_payload(uow=uow, user_uuid=get_jwt_identity(), payload=payload)
        result = BalanceSheetSnapshotDomain.save(uow=uow, payload=payload)
        uow.commit()
    return jsonify(result.model_dump(mode="json")), 201


@balance_sheet_snapshot_blueprint.route('/', methods=['GET'])
@jwt_required()
@scopes_required(*_SCOPES)
def list_snapshots():
    _require_balance_sheet()
    params = BalanceSheetSnapshotListParams(**request.args.to_dict())
    with SqlAlchemyUnitOfWork() as uow:
        page = BalanceSheetSnapshotDomain.list(uow=uow, currency=params.target_currency,
                                               page=params.page, per_page=params.per_page)
    return jsonify(page.model_dump(mode="json")), 200


@balance_sheet_snapshot_blueprint.route('/<string:uuid>', methods=['GET'])
@jwt_required()
@scopes_required(*_SCOPES)
def get_snapshot(uuid: str):
    _require_balance_sheet()
    with SqlAlchemyUnitOfWork() as uow:
        result = BalanceSheetSnapshotDomain.get(uow=uow, uuid=uuid, currency=_currency())
    return jsonify(result.model_dump(mode="json")), 200


@balance_sheet_snapshot_blueprint.route('/<string:uuid>', methods=['DELETE'])
@jwt_required()
@scopes_required(*_SCOPES)
def delete_snapshot(uuid: str):
    _require_balance_sheet()
    with SqlAlchemyUnitOfWork() as uow:
        result = BalanceSheetSnapshotDomain.delete(uow=uow, uuid=uuid)
        uow.commit()
    return jsonify(result.model_dump(mode="json")), 200
