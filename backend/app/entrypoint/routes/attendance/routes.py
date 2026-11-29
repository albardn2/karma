"""HR attendance.

The kiosk routes (scan, today) are open to the HR role and admins: a kiosk is a
computer signed in as an HR user. Analytics and the working-hours policy are
admin-only; scopes_required keeps an admin-only route closed to every
non-admin, whatever their per-user permissions grant.
"""
from datetime import datetime

from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.attendance.analytics import attendance_analytics
from app.domains.attendance.policy import load_policy, save_policy
from app.domains.attendance.scan import record_scan, scans_today
from app.dto.attendance import AnalyticsParams, AttendancePolicyBody, ScanRequest
from app.dto.auth import PermissionScope
from app.entrypoint.routes.attendance import attendance_blueprint
from app.entrypoint.routes.common.auth import scopes_required

KIOSK_SCOPES = (
    PermissionScope.HR.value,
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
)
ADMIN_SCOPES = (PermissionScope.ADMIN.value, PermissionScope.SUPER_ADMIN.value)


@attendance_blueprint.route('/scan', methods=['POST'])
@jwt_required()
@scopes_required(*KIOSK_SCOPES)
def scan():
    payload = ScanRequest(**(request.json or {}))
    with SqlAlchemyUnitOfWork() as uow:
        result = record_scan(uow, payload.code, get_jwt_identity(), datetime.utcnow())
    return jsonify(result.model_dump(mode='json')), 200 if result.duplicate else 201


@attendance_blueprint.route('/today', methods=['GET'])
@jwt_required()
@scopes_required(*KIOSK_SCOPES)
def today():
    with SqlAlchemyUnitOfWork() as uow:
        result = scans_today(uow, datetime.utcnow())
    return jsonify(result.model_dump(mode='json')), 200


@attendance_blueprint.route('/analytics', methods=['GET'])
@jwt_required()
@scopes_required(*ADMIN_SCOPES)
def analytics():
    params = AnalyticsParams(**request.args.to_dict())
    with SqlAlchemyUnitOfWork() as uow:
        result = attendance_analytics(uow, params, datetime.utcnow())
    return jsonify(result.model_dump(mode='json')), 200


@attendance_blueprint.route('/policy', methods=['GET'])
@jwt_required()
@scopes_required(*ADMIN_SCOPES)
def get_policy():
    with SqlAlchemyUnitOfWork() as uow:
        result = load_policy(uow)
    return jsonify(result.model_dump(mode='json')), 200


@attendance_blueprint.route('/policy', methods=['PUT'])
@jwt_required()
@scopes_required(*ADMIN_SCOPES)
def put_policy():
    body = AttendancePolicyBody(**(request.json or {}))
    with SqlAlchemyUnitOfWork() as uow:
        result = save_policy(uow, body, get_jwt_identity())
    return jsonify(result.model_dump(mode='json')), 200
