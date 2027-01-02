"""Who may do what with stock by default: the spec's permission table."""
import pytest

from app.entrypoint.routes.common.permissions import MODULE_SET, RESOURCE_SET, ROLE_PRESETS_BASELINE

EVERYONE = set(ROLE_PRESETS_BASELINE)
ACCOUNTABLE = {"operation_manager", "accountant"}


def holders(resource, action):
    return {r for r, p in ROLE_PRESETS_BASELINE.items() if action in p["endpoints"].get(resource, [])}


@pytest.mark.parametrize("resource, action, roles", [
    ("process", "create", {"operation_manager", "operator"}),
    ("batch_output", "create", {"operation_manager"}),
    ("stock_count", "create", ACCOUNTABLE | {"operator", "warehouse_keeper"}),
    ("stock_count", "update", ACCOUNTABLE | {"operator", "warehouse_keeper"}),
    ("stock_count_posting", "read", ACCOUNTABLE),
    ("stock_count_posting", "create", ACCOUNTABLE),
    ("inventory", "create", ACCOUNTABLE),       # opening stock and write-offs
    ("inventory", "update", ACCOUNTABLE | {"operator", "warehouse_keeper"}),
    ("inventory_event", "create", set()),       # history is read-only, admins included
    ("inventory_event", "update", set()),
    ("inventory_event", "delete", set()),
    ("inventory_event", "read", EVERYONE - {"hr"}),
])
def test_default_grants(resource, action, roles):
    assert holders(resource, action) == roles


def test_the_new_resources_and_menu_can_be_granted():
    assert {"batch_output", "stock_count", "stock_count_posting"} <= RESOURCE_SET
    assert "stock-counts" in MODULE_SET
    assert {r for r, p in ROLE_PRESETS_BASELINE.items() if "stock-counts" in p["modules"]} == holders(
        "stock_count", "read")
