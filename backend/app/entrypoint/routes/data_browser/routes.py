"""Read-only Data Browser API (SE16-style) for it_support ("IT Admin"), admin and superuser.

GET  /data-browser/tables                  the allowlisted tables with row counts
GET  /data-browser/tables/<name>           one table's columns, operators and limits
POST /data-browser/tables/<name>/query     a page of rows (POST only because the
                                           filter body is structured; nothing is written)

There are no write routes. Rows are always limited to the caller's company, and
statements run in a READ ONLY transaction (see app/domains/data_browser/executor.py).
Every table-list load and record query is written to data_browser_audit_log.
"""
import math

from flask import g, jsonify, request
from flask_jwt_extended import get_jwt_identity

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.data_browser import config, executor
from app.domains.data_browser.query import build_query, count_rows
from app.domains.data_browser.schema import TABLE_SPECS, get_spec
from app.dto.data_browser import DataBrowserQuery
from app.entrypoint.routes.common.auth import data_browser_access_required
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError
from app.entrypoint.routes.data_browser import data_browser_blueprint
from models.common import DataBrowserAuditLog


def _spec_or_404(name: str):
    spec = get_spec(name)
    if spec is None:
        # same answer for "does not exist" and "not allowlisted": the API does not
        # confirm which other tables are in the database
        raise NotFoundError(f"Table {name!r} is not available in the Data Browser")
    return spec


def _audit(**fields) -> None:
    with SqlAlchemyUnitOfWork() as uow:
        uow.data_browser_audit_repository.save(
            model=DataBrowserAuditLog(
                account_uuid=g.account_uuid,
                user_uuid=get_jwt_identity(),
                **fields,
            ),
            commit=False,
        )
        uow.commit()


@data_browser_blueprint.route("/tables", methods=["GET"])
@data_browser_access_required
def list_tables():
    account_uuid = g.account_uuid
    counts = executor.run_counts(
        {name: count_rows(spec, account_uuid) for name, spec in TABLE_SPECS.items()}
    )
    tables = sorted(
        (
            {"name": name, "label": spec.label, "row_count": counts.get(name)}
            for name, spec in TABLE_SPECS.items()
        ),
        key=lambda t: t["label"].lower(),
    )
    _audit(action="list_tables")
    return jsonify(tables), 200


@data_browser_blueprint.route("/tables/<string:name>", methods=["GET"])
@data_browser_access_required
def table_detail(name: str):
    spec = _spec_or_404(name)
    return jsonify({
        "name": spec.name,
        "label": spec.label,
        "primary_key": list(spec.primary_key),
        "columns": [
            {
                "name": c.name,
                "category": c.category,
                "filterable": c.filterable,
                "sortable": c.sortable,
                "operators": c.operators,
            }
            for c in spec.columns
        ],
        "page_sizes": config.PAGE_SIZES,
        "default_per_page": config.DEFAULT_PER_PAGE,
        "max_rows": config.MAX_ROWS,
    }), 200


@data_browser_blueprint.route("/tables/<string:name>/query", methods=["POST"])
@data_browser_access_required
def query_table(name: str):
    spec = _spec_or_404(name)
    body = request.get_json(silent=True)
    if body is None:
        body = {}
    if not isinstance(body, dict):
        raise BadRequestError("Request body must be a JSON object")
    payload = DataBrowserQuery(**body)
    built = build_query(spec, payload, g.account_uuid)
    total, rows = executor.run_query(built)
    _audit(
        action="query",
        table_name=spec.name,
        columns=payload.columns,
        filters=[f.model_dump() for f in payload.filters],
        sort=[s.model_dump() for s in payload.sort],
        page=built.page,
        per_page=built.per_page,
        result_total=total,
    )
    return jsonify({
        "table": spec.name,
        "columns": built.columns,
        "rows": rows,
        "total": total,
        "page": built.page,
        "per_page": built.per_page,
        "pages": math.ceil(total / built.per_page) if total else 0,
        "max_rows": config.MAX_ROWS,
    }), 200
