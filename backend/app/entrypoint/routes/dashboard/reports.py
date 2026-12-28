"""Reporting & Analytics: the tabular reports behind /dashboards.

GET /dashboard/reports/<report_id>        JSON for the screen
GET /dashboard/reports/<report_id>?format=xlsx&lang=ar    the same report as Excel
GET /dashboard/reports/filters            the options the filter bar offers

They live on the dashboard blueprint so the existing `dashboard` module grant
covers them, and each report id is also a DASHBOARD_CATALOG entry, so the
super-admin role assignment decides who sees which report. That assignment is
checked here too, not only in the client: these reports carry every customer's
debt, and a hidden link is not access control.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta

from flask import Response, g, jsonify, request
from flask_jwt_extended import jwt_required

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.reporting import balance_sheet, income_statement, reports, sku_cost, xlsx
from app.dto.auth import PermissionScope
from app.dto.common_enums import Currency
from app.entrypoint.routes.common.auth import scopes_required
from app.entrypoint.routes.common.errors import ApiError, BadRequestError, NotFoundError
from app.entrypoint.routes.dashboard import dashboard_blueprint
from models.common import Customer

REPORT_IDS = ("aging-receivables", "customer-balances", "open-receivables", "sales-summary", "sku-cost-margin",
              "balance-sheet", "income-statement")
# reports filtered by a range of invoice dates rather than an as-of day
_RANGE_REPORTS = ("sales-summary", "sku-cost-margin")

_SCOPES = (
    PermissionScope.ADMIN.value,
    PermissionScope.SUPER_ADMIN.value,
    PermissionScope.OPERATION_MANAGER.value,
    PermissionScope.ACCOUNTANT.value,
)


def _date_arg(name: str, default: date) -> date:
    raw = (request.args.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = date.fromisoformat(raw)
    except ValueError:
        raise BadRequestError(f"{name} must be a date (YYYY-MM-DD)")
    if value == date.max:  # the reports read up to the day after, which does not exist
        raise BadRequestError(f"{name} is out of range")
    return value


def _target() -> Currency:
    raw = (request.args.get("target_currency") or "").strip().upper()
    try:
        return Currency(raw) if raw else Currency.USD
    except ValueError:
        raise BadRequestError("target_currency must be one of " + ", ".join(c.value for c in Currency))


def _str_arg(name: str):
    v = (request.args.get(name) or "").strip()
    return v or None


def _range(today: date) -> tuple[date, date]:
    date_to = _date_arg("to", today)
    date_from = _date_arg("from", date_to.replace(day=1))
    if date_from > date_to:
        raise BadRequestError("from must be on or before to")
    if (date_to - date_from) > timedelta(days=3 * 366):
        raise BadRequestError("The date range can be at most three years")
    return date_from, date_to


def _amount_arg(name: str) -> float:
    raw = (request.args.get(name) or "").strip().replace(",", "")
    if not raw:
        return 0.0
    try:
        value = float(raw)
    except ValueError:
        raise BadRequestError(f"{name} must be a number")
    if not math.isfinite(value):  # float() reads "nan" and "inf", which are not valid JSON
        raise BadRequestError(f"{name} must be a number")
    return value


def _require_report(report_id: str) -> None:
    allowed = getattr(g, "user_dashboards", None)
    if allowed is not None and report_id not in allowed:
        raise ApiError("This report is not assigned to your role", 403)


@dashboard_blueprint.route("/reports/filters", methods=["GET"])
@jwt_required()
@scopes_required(*_SCOPES)
def report_filters():
    with SqlAlchemyUnitOfWork() as uow:
        return jsonify(reports.filter_options(uow)), 200


@dashboard_blueprint.route("/reports/sku-cost-margin/history", methods=["GET"])
@jwt_required()
@scopes_required(*_SCOPES)
def sku_cost_history():
    """One SKU's lot costs over time and its monthly average selling price,
    for the chart under the SKU cost and margin report."""
    _require_report("sku-cost-margin")
    material_uuid = _str_arg("material_uuid")
    if not material_uuid:
        raise BadRequestError("material_uuid is required")
    with SqlAlchemyUnitOfWork() as uow:
        payload = sku_cost.build_sku_cost_history(uow, material_uuid=material_uuid, target=_target())
        if payload is None:
            raise NotFoundError("Product not found")
        uow.commit()  # keep any exchange rates the converter backfilled
    return jsonify(payload), 200


@dashboard_blueprint.route("/reports/<report_id>", methods=["GET"])
@jwt_required()
@scopes_required(*_SCOPES)
def report(report_id: str):
    if report_id not in REPORT_IDS:
        raise ApiError("Unknown report", 404)
    _require_report(report_id)

    today = datetime.utcnow().date()
    target = _target()
    customer_uuid = _str_arg("customer_uuid")
    category = _str_arg("category")

    with SqlAlchemyUnitOfWork() as uow:
        if report_id == "aging-receivables":
            payload = reports.build_aging(
                uow, as_of=_date_arg("as_of", today), target=target,
                customer_uuid=customer_uuid, category=category,
            )
        elif report_id == "customer-balances":
            payload = reports.build_customer_balances(
                uow, as_of=_date_arg("as_of", today), target=target,
                customer_uuid=customer_uuid, category=category,
                include_zero=request.args.get("include_zero") in ("1", "true"),
            )
        elif report_id == "balance-sheet":
            payload = balance_sheet.build_balance_sheet(
                uow, as_of=_date_arg("as_of", today), target=target,
                cash=_amount_arg("cash"), debt=_amount_arg("debt"),
            )
        elif report_id == "income-statement":
            raw = (request.args.get("month") or "").strip()
            try:
                month = date.fromisoformat(raw + "-01") if raw else today.replace(day=1)
            except ValueError:
                raise BadRequestError("month must be YYYY-MM")
            # one day of slack: the browser's current month comes from the
            # local clock, which is already next month after local midnight on
            # the 1st east of UTC
            if month > today + timedelta(days=1):
                raise BadRequestError("month cannot be in the future")
            payload = income_statement.build_income_statement(uow, month=month, target=target, today=today)
        elif report_id == "open-receivables":
            try:
                min_days = max(0, int(request.args.get("min_days") or 0))
            except ValueError:
                raise BadRequestError("min_days must be a whole number")
            payload = reports.build_open_receivables(
                uow, as_of=_date_arg("as_of", today), target=target,
                customer_uuid=customer_uuid, category=category, min_days=min_days,
            )
        else:
            date_from, date_to = _range(today)
            if report_id == "sku-cost-margin":
                payload = sku_cost.build_sku_cost_margin(
                    uow, date_from=date_from, date_to=date_to, target=target,
                    customer_uuid=customer_uuid, category=category,
                )
            else:
                payload = reports.build_sales_summary(
                    uow, date_from=date_from, date_to=date_to, target=target,
                    customer_uuid=customer_uuid, category=category,
                    material_type=_str_arg("material_type"),
                    group_by=_str_arg("group_by") or "material",
                )

        # The converter backfills exchange rates on a gap and does not commit;
        # nothing else here writes, so commit to keep those rates and spare the
        # next run the same pull.
        uow.commit()

        if (request.args.get("format") or "").lower() != "xlsx":
            return jsonify(payload), 200

        customer_name = None
        if customer_uuid:
            c = (
                uow.session.query(Customer)
                .filter(Customer.account_uuid == uow.account_uuid, Customer.uuid == customer_uuid)
                .one_or_none()
            )
            customer_name = reports.customer_display_name(c) if c else None

    body = xlsx.render(payload, lang=request.args.get("lang") or "en", customer_name=customer_name)
    stamp = (payload["filters"].get("as_of") or payload["filters"].get("to") or today.isoformat())
    filename = f"{report_id}-{stamp}.xlsx"
    return Response(
        body,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
