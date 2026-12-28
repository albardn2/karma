"""Aging buckets, open-item arithmetic and the Excel export of the reports.

The SQL in receivables.load_items needs a real database, which this suite does
not have; it was checked against Invoice.net_amount_due on a seeded local DB.
"""
from datetime import date, datetime
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.domains.reporting import xlsx
from app.domains.reporting.receivables import KIND_CREDIT_NOTE, KIND_INVOICE, ReceivableItem, cutoff_for
from app.domains.reporting.reports import bucket_for


@pytest.mark.parametrize("days,bucket", [
    (0, "b0_30"), (30, "b0_30"), (31, "b31_60"), (60, "b31_60"), (61, "b61_90"),
    (90, "b61_90"), (91, "b91_120"), (120, "b91_120"), (121, "b120_plus"), (900, "b120_plus"),
])
def test_bucket_edges_are_inclusive(days, bucket):
    assert bucket_for(days) == bucket


def _item(**kw):
    base = dict(kind=KIND_INVOICE, uuid="i", number=1, customer_uuid="c",
                date=datetime(2026, 9, 1, 15), due_date=None, currency="USD",
                original=100.0, settled=0.0)
    base.update(kw)
    return ReceivableItem(**base)


def test_days_count_from_the_invoice_date_not_the_time():
    assert _item().days_outstanding(date(2026, 10, 1)) == 30


def test_an_item_dated_after_as_of_never_has_negative_age():
    assert _item().days_outstanding(date(2026, 8, 1)) == 0


def test_settled_within_tolerance_is_not_open():
    # 12.30 paid as 3 x 4.10 leaves float dust, not a debt
    assert not _item(original=12.30, settled=4.10 + 4.10 + 4.10).is_open


def test_unpaid_credit_note_is_open_and_negative():
    cn = _item(kind=KIND_CREDIT_NOTE, number=None, original=-10.0, settled=0.0)
    assert cn.is_open and cn.open_amount == -10.0


def test_cutoff_includes_the_whole_as_of_day():
    assert cutoff_for(date(2026, 9, 30)) == datetime(2026, 10, 1)


def test_xlsx_keeps_real_numbers_and_flips_for_arabic():
    payload = {
        "report": "aging-receivables", "target_currency": "USD",
        "filters": {"as_of": "2026-12-01"},
        "columns": [
            {"key": "customer", "kind": "text", "label": {"en": "Customer", "ar": "العميل"}},
            {"key": "total", "kind": "money", "label": {"en": "Total", "ar": "الإجمالي"}},
        ],
        "rows": [{"customer": "A", "total": 12.5}, {"customer": "B", "total": 7.5}],
        "totals": {"total": 20.0},
        "unconverted": {"count": 0, "by_currency": {}},
    }
    ws = load_workbook(BytesIO(xlsx.render(payload, lang="ar"))).active
    assert ws.sheet_view.rightToLeft
    values = [row for row in ws.iter_rows(values_only=True)]
    assert ("العميل", "الإجمالي") in values
    assert ("A", 12.5) in values
    assert values[-1] == ("الإجمالي", 20.0)


# --------------------------------------------------------------------------- #
# SKU cost and margin
# --------------------------------------------------------------------------- #

from app.domains.reporting.sku_cost import change_pct, latest_two_known, margin_pct


def test_margin_is_profit_over_price():
    assert margin_pct(10.0, 7.5) == 25.0


def test_selling_below_cost_is_a_negative_margin():
    assert margin_pct(1.0, 1.5) == -50.0


@pytest.mark.parametrize("price,cost", [(None, 1.0), (2.0, None), (0.0, 1.0), (-1.0, 1.0)])
def test_margin_is_unknown_without_a_positive_price_and_a_cost(price, cost):
    assert margin_pct(price, cost) is None


def test_cost_change_is_relative_to_the_previous_lot():
    assert change_pct(1.10, 1.00) == 10.0
    assert change_pct(0.90, 1.00) == -10.0
    assert change_pct(1.0, None) is None
    assert change_pct(1.0, 0.0) is None


def test_latest_cost_skips_lots_whose_cost_is_unknown():
    lots = [{"cost": 1.0}, {"cost": 1.2}, {"cost": None}]
    latest, previous = latest_two_known(lots)
    assert latest["cost"] == 1.2 and previous["cost"] == 1.0


def test_no_costed_lot_means_no_cost():
    assert latest_two_known([{"cost": None}]) == (None, None)
    latest, previous = latest_two_known([{"cost": 2.0}])
    assert latest["cost"] == 2.0 and previous is None


def test_xlsx_without_totals_has_no_total_row():
    payload = {
        "report": "sku-cost-margin", "target_currency": "USD",
        "filters": {"from": "2026-07-01", "to": "2026-12-26"},
        "columns": [
            {"key": "material", "kind": "text", "label": {"en": "Product", "ar": "المنتج"}},
            {"key": "margin_avg", "kind": "pct", "label": {"en": "Margin", "ar": "الهامش"}},
        ],
        "rows": [{"material": "A", "margin_avg": 25.0}, {"material": "B", "margin_avg": None}],
        "totals": {},
        "unconverted": {"count": 0, "by_currency": {}},
    }
    ws = load_workbook(BytesIO(xlsx.render(payload, lang="en"))).active
    values = [row for row in ws.iter_rows(values_only=True)]
    assert values[0][0] == "SKU Cost and Margin"
    assert values[-1] == ("B", None)
    assert not any(v and v[0] == "Total" for v in values)


# --------------------------------------------------------------------------- #
# Sales summary: cost traced from each line to the lots it drew from
# --------------------------------------------------------------------------- #

from app.domains.reporting.reports import category_label, line_costs


class _Query:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *a, **k):
        return self

    def all(self):
        return self._rows


class _Uow:
    account_uuid = "acct"

    def __init__(self, rows):
        self.session = type("S", (), {"query": lambda _s, *a: _Query(rows)})()


@pytest.fixture
def lot_costs(monkeypatch):
    costs = {"lotA": 1.0, "lotB": 2.0, "lotX": None}
    from app.domains.inventory.domain import InventoryDomain
    monkeypatch.setattr(InventoryDomain, "_lot_cost_and_quantity",
                        staticmethod(lambda uow, inventory_uuid, ctx: (costs[inventory_uuid], 0)))
    return costs


def test_a_line_drawn_from_two_lots_costs_their_weighted_mix(lot_costs):
    out = line_costs(_Uow([("l1", "lotA", -6.0), ("l1", "lotB", -4.0)]), ["l1"], {})
    assert out["l1"]["cost"] == pytest.approx(6 * 1.0 + 4 * 2.0)
    assert out["l1"]["uncosted_qty"] == 0


def test_a_return_reduces_what_was_kept_at_the_mix_it_was_drawn(lot_costs):
    # 10 drawn (6 @ 1, 4 @ 2), 5 back: 5 kept at the 1.4 average
    out = line_costs(_Uow([("l1", "lotA", -6.0), ("l1", "lotB", -4.0), ("l1", "lotA", 5.0)]), ["l1"], {})
    assert out["l1"]["cost"] == pytest.approx(5 * 1.4)


def test_a_lot_of_unknown_cost_is_disclosed_not_priced(lot_costs):
    out = line_costs(_Uow([("l1", "lotA", -5.0), ("l1", "lotX", -5.0)]), ["l1"], {})
    assert out["l1"]["cost"] == pytest.approx(5.0)
    assert out["l1"]["uncosted_qty"] == pytest.approx(5.0)


def test_an_unfulfilled_line_has_no_cost_entry(lot_costs):
    assert line_costs(_Uow([]), ["l1"], {}) == {}


def test_customer_categories_are_labelled_in_both_languages():
    assert category_label("distributer") == {"en": "Distributor", "ar": "موزّع"}
    assert category_label(None)["en"] == "No category"


# --------------------------------------------------------------------------- #
# Balance sheet
# --------------------------------------------------------------------------- #

from app.domains.reporting.balance_sheet import net_book_value


def test_straight_line_depreciation():
    # 12,000 at 20% a year, held exactly 2 years (731 days incl. a leap day)
    assert net_book_value(12000, 20, datetime(2024, 1, 1), date(2026, 1, 1)) == pytest.approx(12000 * (1 - 0.2 * 731 / 365.25))


def test_a_fully_depreciated_asset_is_worth_zero_not_negative():
    assert net_book_value(8000, 25, datetime(2019, 6, 1), date(2026, 12, 26)) == 0


def test_an_asset_bought_after_the_as_of_day_is_not_depreciated():
    assert net_book_value(5000, 20, datetime(2027, 3, 1), date(2026, 12, 26)) == 5000


def test_xlsx_renders_the_flattened_balance_sheet():
    payload = {
        "report": "balance-sheet", "target_currency": "USD",
        "filters": {"as_of": "2026-12-26"},
        "columns": [
            {"key": "line", "kind": "text", "label": {"en": "Line", "ar": "البند"}},
            {"key": "amount", "kind": "money", "label": {"en": "Amount", "ar": "المبلغ"}},
        ],
        "rows": [
            {"line": {"en": "Assets", "ar": "الأصول"}, "amount": None},
            {"line": {"en": "    Receivables", "ar": "    الذمم المدينة"}, "amount": 100.0},
            {"line": {"en": "Total assets", "ar": "إجمالي الأصول"}, "amount": 100.0},
        ],
        "totals": {},
        "unconverted": {"count": 0, "by_currency": {}},
    }
    values = [r for r in load_workbook(BytesIO(xlsx.render(payload, lang="en"))).active.iter_rows(values_only=True)]
    assert values[0][0] == "Balance Sheet"
    assert ("    Receivables", 100.0) in values and values[-1] == ("Total assets", 100.0)


# --------------------------------------------------------------------------- #
# Balance sheet snapshots
# --------------------------------------------------------------------------- #

from types import SimpleNamespace

from app.domains.balance_sheet_snapshot.domain import month_of, read as read_snapshot
from app.dto.balance_sheet_snapshot import BalanceSheetSnapshotCreate
from app.dto.common_enums import Currency


def test_a_snapshot_belongs_to_the_month_of_its_as_of_day():
    assert month_of(date(2026, 11, 30)) == "2026-11"
    assert month_of(date(2027, 1, 1)) == "2027-01"


def _snap(**kw):
    base = dict(uuid="s", month="2026-12", as_of=date(2026, 12, 26), input_currency="USD", cash=5000.0,
                debt=2000.0, created_by_uuid=None, created_by_name="Admin", created_at=datetime(2026, 12, 26),
                updated_at=datetime(2026, 12, 26), sheets={"USD": {"x": 1}, "SYP": {"x": 144}})
    base.update(kw)
    return SimpleNamespace(**base)


def test_a_snapshot_is_read_in_the_currency_asked_for():
    assert read_snapshot(_snap(), Currency.SYP).sheet == {"x": 144}
    assert read_snapshot(_snap(), Currency.USD).sheet == {"x": 1}


def test_a_currency_that_could_not_be_converted_reads_as_no_sheet():
    assert read_snapshot(_snap(sheets={"USD": {"x": 1}}), Currency.SYP).sheet is None


def test_saving_takes_only_the_known_fields():
    with pytest.raises(Exception):
        BalanceSheetSnapshotCreate(as_of="2026-12-26", sections=[])
    p = BalanceSheetSnapshotCreate(as_of="2026-12-26", target_currency="SYP", cash="1500")
    assert p.cash == 1500.0 and p.debt == 0.0 and p.target_currency == Currency.SYP


from app.domains.reporting.reports import format_order_items


def test_order_items_read_as_one_line_sorted_by_material():
    lines = [("Sugar", 5, "bag"), ("rice", 10, "kg"), ("Oil", 2, None)]
    assert format_order_items(lines) == "Oil × 2, rice × 10 kg, Sugar × 5 bag"


def test_an_order_with_no_live_items_formats_empty():
    assert format_order_items([]) == ""


# --- income statement -------------------------------------------------------

from app.domains.reporting.income_statement import (
    _Buckets,
    assemble,
    expense_categories,
    reconciliation,
    expense_line,
    month_periods,
)


def test_every_expense_category_is_a_line_of_its_own():
    lines = {ln["key"] for ln in assemble(_Buckets(month_periods(date(2026, 3, 1), today=date(2026, 12, 26))))}
    for c in expense_categories():
        assert "x:" + c in lines


def test_a_category_outside_the_enum_counts_as_other_not_dropped():
    assert expense_line("rent") == "rent"
    assert expense_line("Rent ") == "rent"
    assert expense_line("retired_category") == "other"


def test_periods_cover_the_month_the_previous_month_and_the_year():
    p = month_periods(date(2026, 3, 1), today=date(2026, 12, 26))
    assert p["this"] == (date(2026, 3, 1), date(2026, 3, 31))
    assert p["last"] == (date(2026, 2, 1), date(2026, 2, 28))
    assert p["ytd"] == (date(2026, 1, 1), date(2026, 3, 31))


def test_the_current_month_runs_to_today_and_january_looks_back_a_year():
    p = month_periods(date(2027, 1, 1), today=date(2027, 1, 10))
    assert p["this"] == (date(2027, 1, 1), date(2027, 1, 10))
    assert p["last"] == (date(2026, 12, 1), date(2026, 12, 31))
    assert p["ytd"] == (date(2027, 1, 1), date(2027, 1, 10))


def test_subtotals_add_up_to_operating_profit():
    b = _Buckets(month_periods(date(2026, 3, 1), today=date(2026, 12, 26)))
    for period in ("this", "ytd"):
        b.add("gross_sales", period, 1000.0)
        b.add("cogs", period, -500.0)
        b.add("x:rent", period, -200.0)
        b.add("x:other", period, -50.0)
    lines = assemble(b)
    by_key = {ln["key"]: ln for ln in lines}
    assert by_key["net_sales"]["values"]["this"] == 1000.0
    assert by_key["gross_profit"]["values"]["this"] == 500.0
    assert by_key["total_opex"]["values"]["this"] == -250.0
    assert by_key["operating_profit"]["values"]["this"] == 250.0
    assert by_key["operating_profit"]["pct"] == 25.0
    assert by_key["operating_profit"]["values"]["last"] == 0.0
    assert lines[-1]["key"] == "operating_profit"


def test_reconciliation_ties_inventory_movement_to_the_cost_of_goods_sold():
    periods = month_periods(date(2026, 3, 1), today=date(2026, 12, 26))
    b = _Buckets(periods)
    for p in ("this", "ytd"):
        b.add("cogs", p, -700.0)
        b.add("purchases", p, 500.0)
        b.add("manual_in", p, 100.0)
    stock = {date(2026, 2, 28): 400.0, date(2026, 3, 31): 300.0,
             date(2026, 1, 31): 400.0, date(2025, 12, 31): 400.0}
    rows = {r["key"]: r for r in reconciliation(b, stock)}
    assert rows["implied"]["values"]["this"] == 700.0  # 400 + 500 + 100 - 300
    assert rows["traced"]["values"]["this"] == 700.0
    assert rows["difference"]["values"]["this"] == 0.0
    assert rows["closing"]["values"]["this"] == -300.0
    assert all(r.get("memo") for r in rows.values())


# --- balance sheet snapshot permission ----------------------------------------

from app.entrypoint.routes.common.permissions import endpoint_allowed


def test_a_permissions_object_saved_before_snapshots_existed_follows_dashboard_read():
    legacy = {"endpoints": {"dashboard": ["read"]}}
    assert endpoint_allowed(legacy, "balance_sheet_snapshot", "POST")
    assert not endpoint_allowed({"endpoints": {"customer": ["read"]}}, "balance_sheet_snapshot", "POST")


def test_an_explicit_snapshot_grant_wins_over_the_dashboard_fallback():
    explicit = {"endpoints": {"dashboard": ["read"], "balance_sheet_snapshot": ["read"]}}
    assert endpoint_allowed(explicit, "balance_sheet_snapshot", "GET")
    assert not endpoint_allowed(explicit, "balance_sheet_snapshot", "POST")


def test_unticked_snapshot_grant_is_a_refusal():
    # the permissions editor stores [] for an unticked row; it must not fall
    # back to the dashboard grant the way a missing key does
    unticked = {"endpoints": {"dashboard": ["read"], "balance_sheet_snapshot": []}}
    for method in ("GET", "POST", "DELETE"):
        assert not endpoint_allowed(unticked, "balance_sheet_snapshot", method)


def test_fixed_assets_use_their_own_currency():
    from unittest.mock import MagicMock

    from app.domains.reporting.balance_sheet import _fixed_assets
    from models.common import FixedAsset

    # entered by hand in SYP: no purchase order line to take a currency from
    asset = FixedAsset(name="Oven", price_per_unit=1_000_000, quantity=1, annual_depreciation_rate=0,
                       purchase_date=datetime(2026, 1, 1), currency="SYP")
    uow = MagicMock()
    uow.session.query.return_value.filter.return_value.all.return_value = [asset]
    seen = []
    _fixed_assets(uow, date(2026, 6, 1), lambda amount, ccy, on: seen.append(ccy) or amount / 10_000)
    assert set(seen) == {"SYP"}


def test_every_expense_category_has_an_arabic_name():
    from app.domains.reporting.income_statement import CATEGORY_LABELS, expense_categories

    assert [c for c in expense_categories() if c not in CATEGORY_LABELS] == []


def test_excel_export_keeps_user_text_as_text():
    from io import BytesIO

    from openpyxl import load_workbook

    from app.domains.reporting import xlsx

    payload = {"report": "aging-receivables", "target_currency": "USD", "filters": {"as_of": "2026-01-01"},
               "columns": [{"key": "customer", "kind": "text", "label": {"en": "Customer", "ar": "العميل"}},
                           {"key": "total", "kind": "money", "label": {"en": "Total", "ar": "الإجمالي"}}],
               "rows": [{"customer": '=HYPERLINK("http://x","y")', "total": 5.0}, {"customer": "a\x0bb", "total": 1.0}],
               "totals": {"total": 6.0}}
    ws = load_workbook(BytesIO(xlsx.render(payload, customer_name="=1+1"))).active
    cells = [c for row in ws.iter_rows() for c in row if c.value is not None]
    assert [c.value for c in cells if c.data_type == "f"] == []
    assert {'=HYPERLINK("http://x","y")', "ab", "=1+1"} <= {c.value for c in cells}
    assert 5 in [c.value for c in cells]


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf"])
def test_cash_and_debt_must_be_finite(bad):
    from flask import Flask
    from pydantic import ValidationError

    from app.entrypoint.routes.common.errors import BadRequestError
    from app.entrypoint.routes.dashboard.reports import _amount_arg

    with Flask(__name__).test_request_context(f"/?cash={bad}"), pytest.raises(BadRequestError):
        _amount_arg("cash")
    with pytest.raises(ValidationError):
        BalanceSheetSnapshotCreate(as_of=date(2026, 1, 1), debt=float(bad))


def test_last_representable_date_is_refused():
    from flask import Flask
    from pydantic import ValidationError

    from app.entrypoint.routes.common.errors import BadRequestError
    from app.entrypoint.routes.dashboard.reports import _date_arg

    with Flask(__name__).test_request_context("/?as_of=9999-12-31"), pytest.raises(BadRequestError):
        _date_arg("as_of", date(2026, 1, 1))
    with pytest.raises(ValidationError):
        BalanceSheetSnapshotCreate(as_of=date.max)


def test_unticking_snapshots_counts_as_a_customised_checklist(monkeypatch):
    from app.entrypoint.routes.common import permissions as perms

    # a role default saved before the resource existed
    legacy = {"modules": [], "endpoints": {"dashboard": ["read"]}}
    monkeypatch.setattr(perms, "resolved_role_presets", lambda: {"accountant": legacy})
    unticked = {"modules": [], "endpoints": {"dashboard": ["read"], "balance_sheet_snapshot": []}}
    assert perms.differs_from_role(unticked, "accountant")
    assert not perms.differs_from_role(dict(legacy), "accountant")
