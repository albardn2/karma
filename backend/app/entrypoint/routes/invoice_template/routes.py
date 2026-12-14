from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.invoice_template.domain import InvoiceTemplateDomain
from app.dto.auth import PermissionScope
from app.dto.invoice_template import (
    InvoiceTemplateCreate,
    InvoiceTemplateListParams,
    InvoiceTemplatePage,
    InvoiceTemplateUpdate,
)
from app.entrypoint.routes.common.auth import add_logged_user_to_payload, scopes_required
from app.entrypoint.routes.invoice_template import invoice_template_blueprint
from models.common import InvoiceTemplate as InvoiceTemplateModel

# Everyone who may read an invoice may read the templates, since printing one
# needs both. Editing how a company's invoices look is a manager's call.
READERS = (
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.ACCOUNTANT.value,
    PermissionScope.SALES.value,
    PermissionScope.DRIVER.value,
)
WRITERS = (
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
)


@invoice_template_blueprint.route('/', methods=['POST'])
@jwt_required()
@scopes_required(*WRITERS)
def create_invoice_template():
    payload = InvoiceTemplateCreate(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        add_logged_user_to_payload(uow=uow, user_uuid=get_jwt_identity(), payload=payload)
        result = InvoiceTemplateDomain.create(uow=uow, payload=payload).model_dump(mode='json')
        uow.commit()
    return jsonify(result), 201


@invoice_template_blueprint.route('/', methods=['GET'])
@jwt_required()
@scopes_required(*READERS)
def list_invoice_templates():
    params = InvoiceTemplateListParams(**request.args)
    with SqlAlchemyUnitOfWork() as uow:
        page_obj = uow.invoice_template_repository.find_all_by_filters_paginated(
            filters=[InvoiceTemplateModel.is_deleted == False],  # noqa: E712
            page=params.page,
            per_page=params.per_page,
            ordering=[InvoiceTemplateModel.is_default.desc(), InvoiceTemplateModel.name],
        )
        result = InvoiceTemplatePage(
            invoice_templates=[InvoiceTemplateDomain.to_read(r) for r in page_obj.items],
            total_count=page_obj.total,
            page=page_obj.page,
            per_page=page_obj.per_page,
            pages=page_obj.pages,
        ).model_dump(mode='json')
    return jsonify(result), 200


@invoice_template_blueprint.route('/default', methods=['GET'])
@jwt_required()
@scopes_required(*READERS)
def get_default_invoice_template():
    """The template printing uses when none is chosen; the built-in fallback
    (uuid null) until the company saves one."""
    with SqlAlchemyUnitOfWork() as uow:
        result = InvoiceTemplateDomain.resolve(uow, template_uuid=None).model_dump(mode='json')
    return jsonify(result), 200


@invoice_template_blueprint.route('/<string:uuid>', methods=['GET'])
@jwt_required()
@scopes_required(*READERS)
def get_invoice_template(uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        result = InvoiceTemplateDomain.resolve(uow, template_uuid=uuid).model_dump(mode='json')
    return jsonify(result), 200


@invoice_template_blueprint.route('/<string:uuid>', methods=['PUT'])
@jwt_required()
@scopes_required(*WRITERS)
def update_invoice_template(uuid: str):
    payload = InvoiceTemplateUpdate(**request.json)
    with SqlAlchemyUnitOfWork() as uow:
        result = InvoiceTemplateDomain.update(uow=uow, uuid=uuid, payload=payload).model_dump(mode='json')
        uow.commit()
    return jsonify(result), 200


@invoice_template_blueprint.route('/<string:uuid>', methods=['DELETE'])
@jwt_required()
@scopes_required(*WRITERS)
def delete_invoice_template(uuid: str):
    with SqlAlchemyUnitOfWork() as uow:
        result = InvoiceTemplateDomain.delete(uow=uow, uuid=uuid).model_dump(mode='json')
        uow.commit()
    return jsonify(result), 200
