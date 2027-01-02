"""Correcting a batch's output. Its own blueprint, apart from `process`, because
the permission check knows only (blueprint, method): on `process`, everyone who
may record a batch could also change its cost."""
from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.process.output import BatchOutputDomain
from app.dto.auth import PermissionScope
from app.dto.batch_output import BatchOutputFinalize
from app.dto.common_enums import Currency
from app.dto.process import ProcessRead
from app.entrypoint.routes.batch_output import batch_output_blueprint
from app.entrypoint.routes.common.auth import scopes_required
from app.entrypoint.routes.common.params import cost_currency_arg

ROLES = (PermissionScope.ADMIN.value, PermissionScope.SUPER_ADMIN.value, PermissionScope.OPERATION_MANAGER.value)


@batch_output_blueprint.route("/<string:process_uuid>", methods=["GET"])
@jwt_required()
@scopes_required(*ROLES)
def get_batch_output(process_uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        result = BatchOutputDomain.read(uow, process_uuid, cost_currency_arg() or Currency.SYP)
        return jsonify(result.model_dump(mode="json")), 200


@batch_output_blueprint.route("/<string:process_uuid>/preview", methods=["POST"])
@jwt_required()
@scopes_required(*ROLES)
def preview_batch_output(process_uuid: str):
    """What finalizing would do. Writes nothing."""
    payload = BatchOutputFinalize(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        result = BatchOutputDomain.read(uow, process_uuid, cost_currency_arg() or Currency.SYP,
                                        payload.outputs, payload.inputs)
        return jsonify(result.model_dump(mode="json")), 200


@batch_output_blueprint.route("/<string:process_uuid>/finalize", methods=["POST"])
@jwt_required()
@scopes_required(*ROLES)
def finalize_batch_output(process_uuid: str):
    payload = BatchOutputFinalize(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        process = BatchOutputDomain.finalize(uow, process_uuid, payload.outputs, get_jwt_identity(),
                                              payload.inputs)
        result = ProcessRead.from_orm(process).model_dump(mode="json")
        uow.commit()
    return jsonify(result), 200


@batch_output_blueprint.route("/<string:process_uuid>/reopen", methods=["POST"])
@jwt_required()
@scopes_required(PermissionScope.ADMIN.value, PermissionScope.SUPER_ADMIN.value)
def reopen_batch_output(process_uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        process = BatchOutputDomain.reopen(uow, process_uuid, get_jwt_identity())
        result = ProcessRead.from_orm(process).model_dump(mode="json")
        uow.commit()
    return jsonify(result), 200
