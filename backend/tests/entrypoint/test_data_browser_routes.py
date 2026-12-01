"""Data Browser API: only it_support ("IT Admin"), admin and superuser get in, on every route.

Runs the real request chokepoint (_load_request_identity) and the real JWT
handling against a stubbed database, so the role decision is the one production
makes: g.user_scopes is loaded from the user ROW, not the token. The executor is
stubbed too; what it returns is built from the columns the query builder chose,
so a sensitive column leaking through the builder would show up in the response.
"""
from collections import namedtuple

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

import app.adapters.unit_of_work.sqlalchemy_unit_of_work as uow_mod
from app import _load_request_identity
from app.domains.data_browser import executor
from app.entrypoint.routes.common import permissions
from app.entrypoint.routes.common.errors import register_error_handlers
from app.entrypoint.routes.data_browser import data_browser_blueprint, routes as db_routes

AccountRow = namedtuple("AccountRow", "is_blocked permissions is_verified is_deleted")
VERIFIED = AccountRow(False, None, True, False)
UNVERIFIED = AccountRow(False, None, False, False)

ENDPOINTS = [
    ("GET", "/data-browser/tables", None),
    ("GET", "/data-browser/tables/customer_order", None),
    ("POST", "/data-browser/tables/customer_order/query", {}),
]


class _User:
    def __init__(self, scope, account_uuid="acct-1"):
        self.uuid = "user-1"
        self.permission_scope = scope
        self.account_uuid = account_uuid
        self.permissions = None
        self.is_deleted = False
        self.is_active = True

    @property
    def is_admin(self):
        return bool({"admin", "superuser"} & set(self.permission_scope.split(",")))

    @property
    def is_superuser(self):
        return "superuser" in self.permission_scope.split(",")


class _Query:
    def __init__(self, row):
        self._row = row

    def filter(self, *_a, **_k):
        return self

    filter_by = filter

    def first(self):
        return self._row

    def one_or_none(self):
        return None


class _Uow:
    """Serves the chokepoint's two lookups and captures audit writes."""
    audits: list = []

    def __init__(self, user, account_row):
        self._account_row = account_row

        class _UserRepo:
            def find_one(self, **_k):
                return user

        class _AuditRepo:
            def save(self, model, commit=False):
                _Uow.audits.append(model)

        self.user_repository = _UserRepo()
        self.data_browser_audit_repository = _AuditRepo()
        self.session = self
        self.account_uuid = user.account_uuid if user else None

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def query(self, *_a):
        return _Query(self._account_row)

    def commit(self):
        pass


@pytest.fixture
def calls(monkeypatch):
    """Records what reached the executor."""
    seen = {"queries": [], "counts": []}

    def fake_run_query(built):
        seen["queries"].append(built)
        return 1, [{name: f"value-of-{name}" for name in built.columns}]

    def fake_run_counts(statements):
        seen["counts"].append(statements)
        return {name: 0 for name in statements}

    monkeypatch.setattr(executor, "run_query", fake_run_query)
    monkeypatch.setattr(executor, "run_counts", fake_run_counts)
    # role presets and dashboards read platform settings; keep them hermetic
    monkeypatch.setattr(permissions, "role_overrides", lambda: {})
    monkeypatch.setattr(permissions, "role_dashboard_overrides", lambda: {})
    return seen


def _client(monkeypatch, scope, account_row=VERIFIED):
    user = _User(scope)
    _Uow.audits = []
    factory = lambda *a, **kw: _Uow(user, account_row)  # noqa: E731
    monkeypatch.setattr(uow_mod, "SqlAlchemyUnitOfWork", factory)
    monkeypatch.setattr(db_routes, "SqlAlchemyUnitOfWork", factory)

    flask_app = Flask(__name__)
    flask_app.config["JWT_SECRET_KEY"] = "test-secret-not-real-0123456789abcdef"
    JWTManager(flask_app)
    flask_app.before_request(_load_request_identity)
    flask_app.register_blueprint(data_browser_blueprint, url_prefix="/data-browser")
    register_error_handlers(flask_app)

    with flask_app.app_context():
        # the token claims superuser for every caller: it must not matter, the
        # decision comes from the user row
        token = create_access_token(identity="user-1", additional_claims={"scopes": ["superuser", "admin"]})
    client = flask_app.test_client()
    return client, {"Authorization": f"Bearer {token}"}


def _call(client, headers, method, path, body):
    if method == "GET":
        return client.get(path, headers=headers)
    return client.post(path, headers=headers, json=body)


# ---------------------------------------------------------------- role enforcement

REFUSED = [
    "sales", "sales_manager", "accountant", "operator", "operation_manager",
    "driver", "warehouse_keeper", "",
]
ALLOWED = ["it_support", "admin", "superuser", "superuser,admin", "admin,it_support", "sales,it_support"]


@pytest.mark.parametrize("scope", REFUSED)
@pytest.mark.parametrize("method,path,body", ENDPOINTS)
def test_every_endpoint_refuses_other_roles(monkeypatch, calls, scope, method, path, body):
    client, headers = _client(monkeypatch, scope)
    resp = _call(client, headers, method, path, body)
    assert resp.status_code == 403
    # refused by the Data Browser gate itself, not by something incidental
    assert resp.get_json()["msg"] == "Forbidden — IT Admin or admin only"
    assert not calls["queries"] and not calls["counts"], "the database was queried for a refused caller"
    assert _Uow.audits == []


@pytest.mark.parametrize("scope", ALLOWED)
@pytest.mark.parametrize("method,path,body", ENDPOINTS)
def test_it_support_admin_and_superuser_are_allowed(monkeypatch, calls, scope, method, path, body):
    client, headers = _client(monkeypatch, scope)
    assert _call(client, headers, method, path, body).status_code == 200


@pytest.mark.parametrize("scope", ["not_it_support", "it_support_x", "sub_admin", "administrator", "superusers"])
def test_role_names_are_matched_whole_not_by_substring(monkeypatch, calls, scope):
    client, headers = _client(monkeypatch, scope)
    assert client.get("/data-browser/tables", headers=headers).status_code == 403


@pytest.mark.parametrize("scope", ["it_support", "admin"])
@pytest.mark.parametrize("method,path,body", ENDPOINTS)
def test_an_unverified_company_is_refused(monkeypatch, calls, scope, method, path, body):
    client, headers = _client(monkeypatch, scope, account_row=UNVERIFIED)
    resp = _call(client, headers, method, path, body)
    assert resp.status_code == 403
    assert resp.get_json()["code"] == "account_unverified"


def test_no_token_is_refused(monkeypatch, calls):
    client, _ = _client(monkeypatch, "it_support")
    assert client.get("/data-browser/tables").status_code == 401


def test_the_it_support_role_reaches_no_other_resource():
    """On its own the role has no preset: no module, no endpoint grant."""
    from app.entrypoint.routes.common.permissions import preset_for_scope
    assert preset_for_scope("it_support") == {"modules": [], "endpoints": {}}


def test_there_are_no_write_routes():
    app = Flask(__name__)
    app.register_blueprint(data_browser_blueprint, url_prefix="/data-browser")
    methods = {
        m for rule in app.url_map.iter_rules() if rule.endpoint.startswith("data_browser.")
        for m in rule.methods
    } - {"HEAD", "OPTIONS"}
    assert methods == {"GET", "POST"}
    post_rules = [
        r.rule for r in app.url_map.iter_rules()
        if r.endpoint.startswith("data_browser.") and "POST" in r.methods
    ]
    assert post_rules == ["/data-browser/tables/<string:name>/query"]


# ---------------------------------------------------------------- allowlist at the API

@pytest.mark.parametrize("name", ["alembic_version", "account", "spatial_ref_sys", "data_browser_audit_log"])
def test_a_table_outside_the_allowlist_is_404(monkeypatch, calls, name):
    client, headers = _client(monkeypatch, "it_support")
    assert client.get(f"/data-browser/tables/{name}", headers=headers).status_code == 404
    assert client.post(f"/data-browser/tables/{name}/query", headers=headers, json={}).status_code == 404
    assert not calls["queries"]


def test_an_unknown_column_is_400(monkeypatch, calls):
    client, headers = _client(monkeypatch, "it_support")
    resp = client.post("/data-browser/tables/customer_order/query", headers=headers,
                       json={"sort": [{"column": "nope", "dir": "asc"}]})
    assert resp.status_code == 400
    assert not calls["queries"]


def test_the_row_cap_is_applied_by_the_server(monkeypatch, calls):
    from app.domains.data_browser import config
    client, headers = _client(monkeypatch, "it_support")
    resp = client.post("/data-browser/tables/customer_order/query", headers=headers, json={"per_page": 1000000})
    assert resp.status_code == 200
    assert resp.get_json()["per_page"] == config.MAX_ROWS
    assert calls["queries"][0].per_page == config.MAX_ROWS


def test_the_query_is_scoped_to_the_callers_company(monkeypatch, calls):
    client, headers = _client(monkeypatch, "it_support")
    client.post("/data-browser/tables/customer_order/query", headers=headers, json={})
    params = calls["queries"][0].select.compile().params
    assert "acct-1" in params.values()


# ---------------------------------------------------------------- sensitive columns

SENSITIVE = {"password", "rfid_token", "permissions"}


def test_user_table_metadata_never_lists_sensitive_columns(monkeypatch, calls):
    client, headers = _client(monkeypatch, "it_support")
    body = client.get("/data-browser/tables/user", headers=headers).get_json()
    assert not SENSITIVE & {c["name"] for c in body["columns"]}


def test_user_table_rows_never_contain_sensitive_columns(monkeypatch, calls):
    client, headers = _client(monkeypatch, "it_support")
    body = client.post("/data-browser/tables/user/query", headers=headers, json={}).get_json()
    assert body["rows"], "the stub should have returned a row"
    assert not SENSITIVE & set(body["columns"])
    for row in body["rows"]:
        assert not SENSITIVE & set(row)


@pytest.mark.parametrize("payload", [
    {"columns": ["username", "password"]},
    {"filters": [{"column": "password", "op": "is_not_empty"}]},
    {"sort": [{"column": "rfid_token", "dir": "asc"}]},
])
def test_asking_for_a_sensitive_column_is_400(monkeypatch, calls, payload):
    client, headers = _client(monkeypatch, "it_support")
    resp = client.post("/data-browser/tables/user/query", headers=headers, json=payload)
    assert resp.status_code == 400
    assert not calls["queries"]


# ---------------------------------------------------------------- audit

def test_a_query_is_audited_with_user_table_and_filters(monkeypatch, calls):
    client, headers = _client(monkeypatch, "it_support")
    filters = [{"column": "notes", "op": "contains", "value": "late"}]
    resp = client.post("/data-browser/tables/customer_order/query", headers=headers,
                       json={"filters": filters, "sort": [{"column": "created_at", "dir": "desc"}]})
    assert resp.status_code == 200
    assert len(_Uow.audits) == 1
    entry = _Uow.audits[0]
    assert entry.action == "query"
    assert entry.user_uuid == "user-1"
    assert entry.account_uuid == "acct-1"
    assert entry.table_name == "customer_order"
    assert entry.filters[0]["column"] == "notes" and entry.filters[0]["value"] == "late"
    assert entry.sort == [{"column": "created_at", "dir": "desc"}]
    assert entry.result_total == 1


def test_opening_the_table_list_is_audited(monkeypatch, calls):
    client, headers = _client(monkeypatch, "it_support")
    assert client.get("/data-browser/tables", headers=headers).status_code == 200
    assert [a.action for a in _Uow.audits] == ["list_tables"]
