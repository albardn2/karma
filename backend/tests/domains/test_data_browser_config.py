"""The Data Browser's allowlist: what it may expose, and what it must never expose.

The allowlist (app/domains/data_browser/config.py) is the only thing standing
between an IT Admin and the rest of the database, so these pin its invariants
rather than its exact contents — adding a table to the config must keep passing,
adding one that cannot be scoped to a company or leaking a secret must not.
"""
import pytest

from app.domains.data_browser import config
from app.domains.data_browser.schema import (
    TABLE_SPECS, _build_spec, get_spec, is_sensitive,
)
from models.base import Base


def test_every_allowlisted_table_is_an_orm_table_scoped_by_account():
    assert TABLE_SPECS, "the allowlist is empty"
    for name, spec in TABLE_SPECS.items():
        assert name in Base.metadata.tables
        assert "account_uuid" in spec.table.c, f"{name} cannot be scoped to one company"


@pytest.mark.parametrize("name", [
    "alembic_version",       # framework
    "spatial_ref_sys",       # PostGIS
    "account",               # global: every company
    "platform_setting",      # global settings
    "account_ledger_entry",  # platform billing
    "idempotency_record",    # raw response bodies
    "assistant_conversation",
    "data_browser_audit_log",
])
def test_system_global_and_security_tables_are_not_exposed(name):
    assert get_spec(name) is None


def test_a_table_without_account_uuid_is_refused_at_startup():
    with pytest.raises(RuntimeError, match="account_uuid"):
        _build_spec("account", {"label": "Accounts"})


def test_an_unknown_table_is_refused_at_startup():
    with pytest.raises(RuntimeError, match="not an ORM table"):
        _build_spec("no_such_table", {"label": "Nope"})


def test_excluding_an_unknown_column_is_refused_at_startup():
    """A typo in exclude_columns would otherwise silently leave the column exposed."""
    with pytest.raises(RuntimeError, match="unknown columns"):
        _build_spec("user", {"label": "Users", "exclude_columns": ["pasword"]})


def test_no_exposed_column_on_any_table_looks_sensitive():
    for spec in TABLE_SPECS.values():
        for col in spec.columns:
            assert not is_sensitive(col.name), f"{spec.name}.{col.name} is exposed"


def test_the_user_tables_secrets_are_removed():
    names = {c.name for c in get_spec("user").columns}
    assert "password" not in names
    assert "rfid_token" not in names
    assert "permissions" not in names
    # but the ordinary columns are there
    assert {"username", "email", "permission_scope"} <= names


@pytest.mark.parametrize("name", ["password", "PASSWORD_HASH", "rfid_token", "client_secret", "api_key", "apikey"])
def test_sensitive_name_patterns(name):
    assert is_sensitive(name)


def test_limits_are_coherent():
    assert config.DEFAULT_PER_PAGE in config.PAGE_SIZES
    assert max(config.PAGE_SIZES) <= config.MAX_ROWS
