"""Stock counts and write-offs: spec section "Stock count"."""
from datetime import date, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domains.process import domain as process_domain
from app.domains.process.output import BatchOutputDomain
from app.domains.reporting.income_statement import build_income_statement, operating_profit_between
from app.domains.stock_count.allocation import LotBalance, allocate
from app.domains.stock_count.domain import StockCountDomain as Count
from app.dto.batch_output import ActualOutput
from app.dto.common_enums import Currency
from app.dto.inventory import InventoryManualAdd, InventoryWriteOff
from app.dto.stock_count import CountEntry, ReviewEntry, StockCountCreate
from app.dto.stock_reason import StockReason
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError
from models.common import (
    CustomerOrder, CustomerOrderItem, Inventory, InventoryEvent, PurchaseOrder, StockCount, StockCountLine,
)
from tests.domains.stock_db import ACCOUNT, OTHER, T0, Stock


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(process_domain.time, "sleep", lambda _s: None)
    stock = Stock()
    yield stock
    stock.close()


def start(db, *materials, warehouse="w1"):
    return Count.create(db.uow, StockCountCreate(warehouse_uuid=warehouse, material_uuids=list(materials) or None))


def line(db, count, material):
    return db.s.query(StockCountLine).filter_by(stock_count_uuid=count.uuid, material_uuid=material).one()


def enter(db, count, **quantities):
    return Count.enter(db.uow, count.uuid, [
        CountEntry(line_uuid=line(db, count, m).uuid, counted_quantity=q) for m, q in quantities.items()], "keeper")


def note(db, count, material, **fields):
    return Count.annotate(db.uow, count.uuid, [ReviewEntry(line_uuid=line(db, count, material).uuid, **fields)])


def review(db, count, material=None):
    r = Count.review(db.uow, count, Currency.SYP)
    return next(l for l in r.lines if l.material_uuid == material) if material else r


def counted(db, material, quantity, reason="unknown"):
    """One material counted and posted."""
    c = start(db, material)
    enter(db, c, **{material: quantity})
    note(db, c, material, reason=reason)
    return Count.post(db.uow, c.uuid, "boss")


# ---------------------------------------------------- how a difference lands on lots

def lots(*spec):
    return [LotBalance(f"l{i}", q, known) for i, (q, known) in enumerate(spec, 1)]


@pytest.mark.parametrize("balances, difference, changes, unplaced", [
    (lots((50, True), (50, True)), 0, {}, 0),
    (lots((50, True), (50, True)), -30, {"l1": -30}, 0),                        # oldest first
    (lots((50, True), (50, True)), -70, {"l1": -50, "l2": -20}, 0),
    (lots((0, True), (50, True)), -10, {"l2": -10}, 0),                         # an empty lot is passed over
    (lots((50, True), (50, True)), 10, {"l2": 10}, 0),                          # newest gets what was found
    (lots((50, True), (50, False)), 10, {"l1": 10}, 0),                         # newest with a KNOWN cost
    (lots((50, False)), 10, {}, 10),
    (lots(), 10, {}, 10),
    (lots(), -10, {}, -10),
    (lots((-20, True), (50, True)), 0, {"l1": 20, "l2": -20}, 0),               # books agree, one lot owes
    (lots((-20, True), (50, True)), -2, {"l1": 20, "l2": -22}, 0),
    (lots((-20, True)), 25, {"l1": 25}, 0),
    (lots((-20, False)), 25, {"l1": 20}, 5),
    (lots((5, True), (0, True)), -10, {"l1": -5, "l2": -5}, 0),                 # sold since the count
])
def test_allocation(balances, difference, changes, unplaced):
    out = allocate(balances, difference)
    assert out.changes == pytest.approx(changes)
    assert out.unplaced == pytest.approx(unplaced)
    assert sum(out.changes.values()) + out.unplaced == pytest.approx(difference)


# ---------------------------------------------------------------- starting a count

def test_a_full_count_lists_stocked_materials_of_this_company_only(db):
    db.lot("a", "raw", 5, cost=1)
    db.lot("b", "cheese", 0, cost=1)
    db.lot("c", "van", 1, cost=1)
    db.lot("x", "theirs", 5, cost=1, account=OTHER, warehouse="wx")
    detail = Count.detail(db.uow, start(db))
    # an empty lot is listed: stock may be there although the books say none
    assert [l.material_uuid for l in detail.lines] == ["cheese", "raw"]


def test_a_count_by_type_or_by_hand(db):
    db.lot("a", "raw", 5, cost=1)
    db.lot("b", "cheese", 5, cost=1)
    c = Count.create(db.uow, StockCountCreate(warehouse_uuid="w1", material_types=["product"]))
    assert [l.material_uuid for l in Count.detail(db.uow, c).lines] == ["cheese"]
    # by hand, a material never stocked can be counted too
    assert [l.material_uuid for l in Count.detail(db.uow, start(db, "ketchup")).lines] == ["ketchup"]


@pytest.mark.parametrize("material", ["theirs", "van", "nope"])
def test_what_is_not_our_stock_cannot_be_counted(db, material):
    with pytest.raises(BadRequestError, match="do not exist or are not stock"):
        start(db, material)


def test_bad_selections_are_refused(db):
    with pytest.raises(BadRequestError, match="nothing to count"):
        start(db)
    with pytest.raises(NotFoundError):
        start(db, "raw", warehouse="wx")
    for kw in ({"material_uuids": []}, {"material_uuids": ["raw"], "material_types": ["product"]}):
        with pytest.raises(ValidationError):
            StockCountCreate(warehouse_uuid="w1", **kw)


def test_a_material_is_in_one_open_count_at_a_time(db):
    db.lot("a", "raw", 5, cost=1)
    first = start(db, "raw")
    with pytest.raises(BadRequestError, match="another open count: Raw"):
        start(db, "raw", "cheese")
    Count.cancel(db.uow, first.uuid)
    start(db, "raw")


def test_open_orders_are_listed_until_delivered_or_deleted(db):
    for key, fulfilled, deleted in (("open", False, False), ("done", True, False), ("gone", False, True)):
        db.s.add(CustomerOrder(uuid=key, account_uuid=ACCOUNT, customer_uuid="c", created_at=T0, is_deleted=deleted))
        db.s.add(CustomerOrderItem(uuid=f"i-{key}", account_uuid=ACCOUNT, customer_order_uuid=key, material_uuid="raw",
                                   quantity=1, unit="kg", is_fulfilled=fulfilled, is_deleted=False, created_at=T0))
    db.s.flush()
    out = Count.open_orders(db.uow)
    assert out["customer_orders"]["count"] == 1
    assert [o["uuid"] for o in out["customer_orders"]["oldest"]] == ["open"]
    assert out["purchase_orders"] == {"count": 0, "oldest": []}


# ----------------------------------------------------------------------- counting

def test_people_counting_never_see_the_expected_quantity(db):
    db.lot("a", "raw", 800, cost=2)
    c = start(db, "raw")
    enter(db, c, raw=806)
    dump = Count.detail(db.uow, c).model_dump()["lines"][0]
    assert dump["counted_quantity"] == 806
    assert not {"system_quantity", "expected_quantity", "difference", "value"} & set(dump)


def test_what_is_on_vans_does_not_change_the_difference(db):
    db.lot("a", "cheese", 120, cost=11.11)
    db.lot("b", "raw", 800, cost=2)
    db.van("cheese", 10, "v1")
    db.van("cheese", 5, "v2")
    c = start(db, "cheese", "raw")
    enter(db, c, cheese=117, raw=806)
    l = review(db, c, "cheese")
    assert (l.system_quantity, l.vehicle_quantity, l.expected_quantity, l.difference) == (120, None, 120, -3)
    assert l.value == pytest.approx(-33.33) and l.cost_per_unit == pytest.approx(11.11)
    assert review(db, c, "raw").value == pytest.approx(12)


def test_posting_corrects_the_stock_and_not_the_unit_cost(db):
    db.lot("a", "cheese", 120, cost=11.11)
    db.van("cheese", 15)
    counted(db, "cheese", 102, "damaged")
    assert db.on_hand("a") == pytest.approx(102)  # the shelf, whatever the van holds
    assert db.cost("a") == pytest.approx(11.11)
    e = db.s.query(InventoryEvent).filter_by(event_type="stock_count").one()
    assert (e.reason, e.created_by_uuid, e.affect_original) == ("damaged", "boss", False)


def test_a_sale_after_the_count_is_not_a_loss(db):
    db.lot("a", "raw", 100, cost=1)
    c = start(db, "raw")
    enter(db, c, raw=100)
    db.sell("a", 30)
    assert review(db, c, "raw").difference == 0
    Count.post(db.uow, c.uuid, "u")
    assert db.on_hand("a") == pytest.approx(70)


def test_a_recount_takes_a_fresh_reading(db):
    db.lot("a", "raw", 100, cost=1)
    c = start(db, "raw")
    enter(db, c, raw=100)
    db.sell("a", 30)
    enter(db, c, raw=70)
    assert review(db, c, "raw").difference == 0


def test_stock_that_arrives_after_the_count_is_left_alone(db):
    db.lot("a", "raw", 100, cost=1)
    c = start(db, "raw")
    enter(db, c, raw=110)
    db.lot("late", "raw", 50, cost=9)
    db.s.get(Inventory, "late").created_at = datetime.utcnow()
    note(db, c, "raw", reason="unknown")
    Count.post(db.uow, c.uuid, "u")
    assert (db.on_hand("a"), db.on_hand("late")) == (110, 50)


def test_blank_is_not_counted_and_zero_is(db):
    db.lot("a", "raw", 10, cost=1)
    db.lot("b", "cheese", 10, cost=1)
    c = start(db, "raw", "cheese")
    enter(db, c, raw=0)
    note(db, c, "raw", reason="theft_or_missing")
    Count.post(db.uow, c.uuid, "u")
    assert (db.on_hand("a"), db.on_hand("b")) == (0, 10)


def test_an_entry_can_be_cleared(db):
    db.lot("a", "raw", 10, cost=1)
    c = start(db, "raw")
    enter(db, c, raw=3)
    enter(db, c, raw=None)
    row = line(db, c, "raw")
    assert row.counted_at is None and row.system_quantity is None
    with pytest.raises(BadRequestError, match="Nothing has been counted"):
        Count.post(db.uow, c.uuid, "u")


@pytest.mark.parametrize("quantity", [-1, float("nan"), float("inf")])
def test_impossible_counts_are_refused(quantity):
    with pytest.raises(ValidationError):
        CountEntry(line_uuid="l", counted_quantity=quantity)


def test_several_warehouses_are_counted_together(db):
    db.lot("a", "raw", 10, cost=1, warehouse="w1")
    db.lot("b", "raw", 20, cost=1, warehouse="w2")
    c = start(db, "raw")
    assert Count.detail(db.uow, c).lines[0].also_in_warehouses == ["Annex"]
    enter(db, c, raw=30)
    assert review(db, c, "raw").difference == 0


# -------------------------------------------------------------- what stops a post

@pytest.mark.parametrize("quantity, needs", [(100, False), (98, False), (102, False), (97.9, True), (102.1, True)])
def test_a_reason_is_needed_above_two_percent(db, quantity, needs):
    db.lot("a", "raw", 100, cost=1)
    c = start(db, "raw")
    enter(db, c, raw=quantity)
    assert ("needs_reason" in review(db, c, "raw").problems) is needs


def test_anything_found_where_none_was_expected_needs_a_reason(db):
    db.lot("a", "raw", 0, cost=1)
    c = start(db, "raw")
    enter(db, c, raw=1)
    assert review(db, c, "raw").problems == ["needs_reason"]
    with pytest.raises(BadRequestError, match="Raw: needs a reason"):
        Count.post(db.uow, c.uuid, "u")


def test_an_estimated_batch_blocks_its_material_until_finalized(db):
    db.lot("raw-1", "raw", 500, cost=2)
    p = db.batch({"raw": 500}, {"cheese": 100})
    lot = db.out_lot(p, "cheese")
    c = start(db, "cheese")
    enter(db, c, cheese=88)
    note(db, c, "cheese", reason="unknown")
    l = review(db, c, "cheese")
    assert l.problems == ["estimated_batch"] and l.estimated_process_uuids == [p.uuid]
    with pytest.raises(BadRequestError, match="still estimated"):
        Count.post(db.uow, c.uuid, "u")

    # finalized at 90 after the count: only the 2 below the real output are lost
    BatchOutputDomain.finalize(db.uow, p.uuid, [ActualOutput(material_uuid="cheese", quantity=90)], "u")
    assert review(db, c, "cheese").difference == pytest.approx(-2)
    Count.post(db.uow, c.uuid, "u")
    assert db.on_hand(lot) == pytest.approx(88)
    assert db.cost(lot) == pytest.approx(1000 / 90)


def test_a_batch_started_after_the_count_does_not_block_it(db):
    db.lot("raw-1", "raw", 500, cost=2)
    db.lot("old", "cheese", 10, cost=3)
    c = start(db, "cheese")
    enter(db, c, cheese=10)
    p = db.batch({"raw": 500}, {"cheese": 100})
    Count.post(db.uow, c.uuid, "u")
    BatchOutputDomain.finalize(db.uow, p.uuid, [ActualOutput(material_uuid="cheese", quantity=90)], "u")


def test_an_overdrawn_van_does_not_hold_up_a_count(db):
    db.lot("a", "raw", 100, cost=1)
    db.van("raw", -5)
    c = start(db, "raw")
    enter(db, c, raw=100)
    assert review(db, c, "raw").problems == []


def _with_the_old_van_figure(db, count, vans):
    """A line entered while counts still took vans off the expected quantity."""
    line = db.s.query(StockCountLine).filter_by(stock_count_uuid=count.uuid).one()
    line.vehicle_quantity, line.vehicle_negative = vans, True
    db.s.flush()


def test_a_count_open_when_the_van_rule_changed_follows_the_new_one(db):
    # the reported count: 25 on the shelf, books at -6, 25 on vans; it said +56
    db.lot("a", "raw", 10, cost=1)
    db.sell("a", 16)
    c = start(db, "raw")
    enter(db, c, raw=25)
    _with_the_old_van_figure(db, c, 25)
    Count.annotate(db.uow, c.uuid, [ReviewEntry(line_uuid=review(db, c, "raw").uuid, reason="entry_mistake")])
    l = review(db, c, "raw")
    assert (l.vehicle_quantity, l.expected_quantity, l.difference, l.problems) == (None, -6, 31, [])
    Count.post(db.uow, c.uuid, "u")
    assert db.on_hand("a") == pytest.approx(25)
    assert review(db, c, "raw").difference == pytest.approx(31)


def test_a_count_posted_under_the_old_van_rule_still_shows_what_it_booked(db):
    db.lot("a", "raw", 100, cost=1)
    c = counted(db, "raw", 90, "damaged")
    _with_the_old_van_figure(db, c, 15)
    l = review(db, c, "raw")
    assert (l.vehicle_quantity, l.expected_quantity, l.difference) == (15, 85, 5)


def test_a_skipped_material_does_not_hold_up_the_rest(db):
    db.lot("a", "raw", 100, cost=1)
    db.lot("b", "cheese", 100, cost=1)
    c = start(db, "raw", "cheese")
    enter(db, c, raw=99, cheese=50)
    note(db, c, "cheese", is_skipped=True)
    assert review(db, c).can_post
    Count.post(db.uow, c.uuid, "u")
    assert (db.on_hand("a"), db.on_hand("b")) == (99, 100)


def test_found_stock_with_no_known_cost_needs_one(db):
    db.lot("a", "raw", 10)  # cost unknown
    c = start(db, "raw")
    enter(db, c, raw=15)
    note(db, c, "raw", reason="entry_mistake")
    assert review(db, c, "raw").problems == ["needs_cost"]
    note(db, c, "raw", cost_per_unit=4, currency="SYP")
    assert review(db, c, "raw").value == pytest.approx(20)
    Count.post(db.uow, c.uuid, "u")
    new = db.s.query(Inventory).filter(Inventory.material_uuid == "raw", Inventory.uuid != "a").one()
    assert db.on_hand(new.uuid) == 5 and db.cost(new.uuid) == 4
    assert db.on_hand("a") == 10 and new.warehouse_uuid == "w1"


def test_a_loss_of_unknown_cost_is_flagged_not_valued_at_zero(db):
    db.lot("a", "raw", 10)
    c = start(db, "raw")
    enter(db, c, raw=5)
    r = review(db, c)
    assert r.lines[0].value is None and r.uncosted_lines == 1


def test_negative_lots_are_cleared_by_the_count(db):
    db.lot("a", "raw", 10, cost=1)
    db.lot("b", "raw", 50, cost=1)
    db.sell("a", 30)
    c = start(db, "raw")
    enter(db, c, raw=30)
    Count.post(db.uow, c.uuid, "u")
    assert (db.on_hand("a"), db.on_hand("b")) == (0, 30)


# ------------------------------------------------------------ locking and reversal

def test_a_closed_count_cannot_change(db):
    db.lot("a", "raw", 10, cost=1)
    c = counted(db, "raw", 9)
    for call in (lambda: enter(db, c, raw=8), lambda: note(db, c, "raw", reason="damaged"),
                 lambda: Count.post(db.uow, c.uuid, "u"), lambda: Count.cancel(db.uow, c.uuid)):
        with pytest.raises(BadRequestError, match="no longer be changed"):
            call()
    assert db.on_hand("a") == 9


def test_reversing_puts_everything_back(db):
    db.lot("a", "raw", 10)
    c = start(db, "raw")
    enter(db, c, raw=15)
    note(db, c, "raw", reason="unknown", cost_per_unit=4, currency="SYP")
    Count.post(db.uow, c.uuid, "u")
    Count.reverse(db.uow, c.uuid, "boss")
    db.s.expire_all()
    assert db.on_hand("a") == 10
    # the lot the count created goes with it
    assert db.s.query(Inventory).filter_by(material_uuid="raw", is_deleted=False).count() == 1
    row = db.s.get(StockCount, c.uuid)
    assert row.status == "reversed" and row.reversed_by_uuid == "boss"
    with pytest.raises(BadRequestError, match="Only a posted"):
        Count.reverse(db.uow, c.uuid, "u")
    counted(db, "raw", 10)


def test_reversing_keeps_a_created_lot_that_was_sold_from(db):
    c = start(db, "ketchup")
    enter(db, c, ketchup=5)
    note(db, c, "ketchup", reason="unknown", cost_per_unit=4, currency="SYP")
    Count.post(db.uow, c.uuid, "u")
    lot = db.s.query(Inventory).filter_by(material_uuid="ketchup").one().uuid
    db.sell(lot, 2)
    Count.reverse(db.uow, c.uuid, "u")
    assert db.on_hand(lot) == -2 and not db.s.get(Inventory, lot).is_deleted


def test_counts_are_reversed_newest_first(db):
    db.lot("a", "raw", 10, cost=1)
    first, second = counted(db, "raw", 9), counted(db, "raw", 8)
    with pytest.raises(BadRequestError, match="counted again since"):
        Count.reverse(db.uow, first.uuid, "u")
    Count.reverse(db.uow, second.uuid, "u")
    Count.reverse(db.uow, first.uuid, "u")
    assert db.on_hand("a") == 10


def test_another_companys_count_is_not_found(db):
    db.lot("a", "raw", 10, cost=1)
    c = start(db, "raw")
    c.account_uuid = OTHER
    db.s.flush()
    for call in (lambda: Count.get(db.uow, c.uuid), lambda: Count.post(db.uow, c.uuid, "u"),
                 lambda: Count.reverse(db.uow, c.uuid, "u"), lambda: Count.cancel(db.uow, c.uuid)):
        with pytest.raises(NotFoundError):
            call()


def test_a_line_from_another_count_is_not_found(db):
    db.lot("a", "raw", 10, cost=1)
    db.lot("b", "cheese", 10, cost=1)
    one, two = start(db, "raw"), start(db, "cheese")
    with pytest.raises(NotFoundError):
        Count.enter(db.uow, one.uuid, [CountEntry(line_uuid=line(db, two, "cheese").uuid, counted_quantity=1)], "u")


# ---------------------------------------------------------- write-off, opening stock

@pytest.mark.parametrize("sold, held", [(4, 6), (13, -3)])
def test_a_write_off_empties_the_lot_and_keeps_its_cost(db, sold, held):
    db.lot("a", "raw", 10, cost=2)
    db.sell("a", sold)
    event, previous = Count.write_off(db.uow, db.s.get(Inventory, "a"), StockReason.EXPIRED, "u")
    assert previous == held and event.reason == "expired" and event.event_type == "write_off"
    assert db.on_hand("a") == 0 and db.cost("a") == 2


def test_write_offs_that_make_no_sense_are_refused(db):
    db.lot("a", "raw", 0, cost=2)
    with pytest.raises(BadRequestError, match="already at zero"):
        Count.write_off(db.uow, db.s.get(Inventory, "a"), StockReason.EXPIRED, "u")
    db.lot("raw-1", "raw", 500, cost=2)
    p = db.batch({"raw": 400}, {"cheese": 100})
    with pytest.raises(BadRequestError, match="Finalize its output first"):
        Count.write_off(db.uow, db.s.get(Inventory, db.out_lot(p, "cheese")), StockReason.FAILED_BATCH, "u")
    # counted as missing already: a write-off would lose it twice
    c = start(db, "raw")
    enter(db, c, raw=0)
    with pytest.raises(BadRequestError, match="open stock count"):
        Count.write_off(db.uow, db.s.get(Inventory, "raw-1"), StockReason.DAMAGED, "u")


def test_a_write_off_needs_a_reason():
    with pytest.raises(ValidationError):
        InventoryWriteOff()


def test_opening_stock_needs_a_cost_and_free_goods_are_allowed():
    base = dict(material_uuid="m", warehouse_uuid="w", quantity=1)
    for missing in ({}, {"cost_per_unit": 1}, {"currency": "SYP"}, {"cost_per_unit": -1, "currency": "SYP"}):
        with pytest.raises(ValidationError):
            InventoryManualAdd(**base, **missing)
    assert InventoryManualAdd(**base, cost_per_unit=0, currency="SYP").cost_per_unit == 0


# ------------------------------------------------------------------------- reports

def statement(db, month):
    out = build_income_statement(db.uow, month=month, target=Currency.SYP, today=date(2027, 1, 20))
    return {l["key"]: l for l in out["lines"]}


def test_losses_and_gains_reach_gross_profit_by_reason(db):
    db.lot("a", "raw", 100, cost=2)
    db.lot("b", "cheese", 100, cost=5)
    counted(db, "raw", 90, "damaged")
    counted(db, "cheese", 104, "unknown")
    Count.write_off(db.uow, db.s.get(Inventory, "a"), StockReason.EXPIRED, "u")
    for e in db.s.query(InventoryEvent).filter(InventoryEvent.event_type.in_(("stock_count", "write_off"))):
        e.created_at = datetime(2026, 12, 20)
    db.s.flush()
    lines = statement(db, date(2026, 12, 1))
    assert lines["stock_diff"]["values"]["this"] == pytest.approx(-20 + 20 - 180)
    assert lines["gross_profit"]["values"]["this"] == pytest.approx(-180)
    assert {c["label"]["en"]: c["values"]["this"] for c in lines["stock_diff"]["children"]} == {
        "Raw: Damaged": -20, "Raw: Expired": -180, "Cheese: Unknown reason": 20}
    # explained now, so nothing is left in the reconciliation's difference
    assert lines["recon_diff"]["values"]["this"] == pytest.approx(180)
    assert lines["difference"]["values"]["this"] == pytest.approx(0)
    # a gain found by a count is not stock "added by hand"
    assert lines["manual_in"]["values"]["this"] == pytest.approx(200 + 500)


def test_a_december_count_posted_in_january_is_decembers_loss(db):
    db.lot("a", "raw", 100, cost=2)
    c = start(db, "raw")
    enter(db, c, raw=90)
    line(db, c, "raw").counted_at = datetime(2026, 12, 31, 20)
    note(db, c, "raw", reason="damaged")
    Count.post(db.uow, c.uuid, "u")
    assert statement(db, date(2026, 12, 1))["stock_diff"]["values"]["this"] == pytest.approx(-20)
    assert statement(db, date(2027, 1, 1))["stock_diff"]["values"]["this"] == 0


def test_the_balance_sheets_profit_includes_the_losses(db):
    db.lot("a", "raw", 100, cost=2)
    counted(db, "raw", 90, "damaged")
    today = datetime.utcnow().date()
    profit, detail = operating_profit_between(db.uow, date_from=today - timedelta(days=1), date_to=today,
                                              target=Currency.SYP)
    assert profit == pytest.approx(-20) and detail["cost_of_sales"] == pytest.approx(20)


def test_a_reversed_count_leaves_the_statement(db):
    db.lot("a", "raw", 100, cost=2)
    c = counted(db, "raw", 90, "damaged")
    Count.reverse(db.uow, c.uuid, "u")
    today = datetime.utcnow().date()
    profit, _ = operating_profit_between(db.uow, date_from=today - timedelta(days=1), date_to=today,
                                         target=Currency.SYP)
    assert profit == 0
