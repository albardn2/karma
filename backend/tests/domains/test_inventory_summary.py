"""Stock by material: how a material's lots are assembled for the grouped view.

The SQL in summary.material_summary needs a real database, which this suite
does not have; it was checked against a seeded local DB through the endpoint.
"""
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.domains.inventory.summary import _like_term, assemble_lots
from app.dto.inventory import InventorySummaryParams


def _lot(uuid, qty, *, material="m1", wh="w1", original=None, exp=None, day=1):
    return SimpleNamespace(
        uuid=uuid, material_uuid=material, lot_id=f"LOT-{uuid}", warehouse_uuid=wh,
        warehouse_name=f"WH {wh}", qty=qty, original=qty if original is None else original,
        expiration_date=exp, created_at=datetime(2026, 1, day), is_active=True,
    )


def _costs(**by_lot):
    return lambda uuid: by_lot.get(uuid)


def test_next_out_is_the_oldest_lot_with_stock():
    rows = [_lot("a", 0, original=50, day=1), _lot("b", 20, day=2), _lot("c", 30, day=3)]
    lots = assemble_lots(rows, warehouse_uuid=None, cost_of=_costs(b=1.0, c=1.0))["m1"]["lots"]
    assert [l.uuid for l in lots if l.is_next_out] == ["b"]


def test_next_out_ignores_the_warehouse_filter():
    # FIFO draws across warehouses: with w2 selected, its oldest lot is NOT next
    rows = [_lot("a", 10, wh="w1", day=1), _lot("b", 20, wh="w2", day=2)]
    m = assemble_lots(rows, warehouse_uuid="w2", cost_of=_costs(a=1.0, b=1.0))["m1"]
    assert [l.uuid for l in m["lots"]] == ["b"]
    assert not m["lots"][0].is_next_out


def test_value_is_quantity_times_cost_over_the_filtered_lots():
    rows = [_lot("a", 10, wh="w1"), _lot("b", 4, wh="w2")]
    assert assemble_lots(rows, warehouse_uuid=None, cost_of=_costs(a=2.0, b=5.0))["m1"]["value"] == 40.0
    assert assemble_lots(rows, warehouse_uuid="w2", cost_of=_costs(a=2.0, b=5.0))["m1"]["value"] == 20.0


def test_an_uncosted_lot_with_stock_makes_the_value_partial():
    m = assemble_lots([_lot("a", 10), _lot("b", 5)], warehouse_uuid=None, cost_of=_costs(a=2.0))["m1"]
    assert m["value"] == 20.0 and m["value_partial"]
    assert m["lots"][1].cost_per_unit is None and m["lots"][1].value is None


def test_no_known_cost_at_all_is_unknown_not_zero():
    m = assemble_lots([_lot("a", 10)], warehouse_uuid=None, cost_of=_costs())["m1"]
    assert m["value"] is None and not m["value_partial"]


def test_empty_lots_are_listed_but_never_costed():
    asked = []

    def cost_of(uuid):
        asked.append(uuid)
        return 3.0

    m = assemble_lots([_lot("a", 0, original=10), _lot("b", 1e-12)], warehouse_uuid=None, cost_of=cost_of)["m1"]
    assert asked == [] and m["value"] == 0.0 and len(m["lots"]) == 2


def test_negative_lot_stays_visible_and_valued():
    m = assemble_lots([_lot("a", -3, original=10)], warehouse_uuid=None, cost_of=_costs(a=2.0))["m1"]
    assert m["lots"][0].current_quantity == -3 and m["value"] == -6.0
    assert not m["lots"][0].is_next_out


def test_lots_group_by_material_and_expiry_is_a_plain_day():
    rows = [_lot("a", 1, material="m1", exp=datetime(2027, 3, 4, 23, 0)), _lot("b", 1, material="m2")]
    out = assemble_lots(rows, warehouse_uuid=None, cost_of=_costs(a=1.0, b=1.0))
    assert set(out) == {"m1", "m2"}
    assert out["m1"]["lots"][0].expiration_date == "2027-03-04"
    assert out["m2"]["lots"][0].expiration_date is None


def test_search_text_is_matched_literally():
    assert _like_term("50%_off") == "%50\\%\\_off%"


def test_params_reject_unknown_sort_and_huge_pages():
    with pytest.raises(Exception):
        InventorySummaryParams(sort="value")
    with pytest.raises(Exception):
        InventorySummaryParams(per_page=500)
