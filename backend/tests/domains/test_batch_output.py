"""Finalizing a batch's output: spec section "Finalize batch output"."""
from datetime import datetime

import pytest
from pydantic import ValidationError

from app.domains.inventory.estimates import estimated_lot_uuids
from app.domains.process import domain as process_domain
from app.domains.process.output import BatchOutputDomain
from app.dto.batch_output import ActualOutput, BatchOutputFinalize
from app.dto.common_enums import Currency
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError
from models.common import InventoryEvent, Process, StockCount, StockCountLine
from tests.domains.stock_db import OTHER, Stock


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(process_domain.time, "sleep", lambda _s: None)
    stock = Stock()
    # the spec's example: ingredients worth 1,000
    stock.lot("raw-1", "raw", 500, cost=2)
    yield stock
    stock.close()


def total(material="cheese", quantity=90.0):
    return [ActualOutput(material_uuid=material, quantity=quantity)]


def left(material="cheese", quantity=50.0):
    return [ActualOutput(material_uuid=material, left_now=quantity)]


def sold_batch(db, sold=40):
    p = db.batch({"raw": 500}, {"cheese": 100})
    lot = db.out_lot(p, "cheese")
    if sold:
        db.sell(lot, sold)
    return p, lot


def test_the_spec_example_no_cost_is_lost(db):
    p, lot = sold_batch(db)
    assert db.cost(lot) == pytest.approx(10)
    BatchOutputDomain.finalize(db.uow, p.uuid, total(), "u")
    unit = db.cost(lot)
    assert unit == pytest.approx(1000 / 90)
    assert db.on_hand(lot) == pytest.approx(50)
    # 40 sold + 50 left still add up to the 1,000 of ingredients
    assert 40 * unit + db.on_hand(lot) * unit == pytest.approx(1000)


def test_more_output_than_estimated_lowers_the_cost(db):
    p, lot = sold_batch(db)
    BatchOutputDomain.finalize(db.uow, p.uuid, total(quantity=125), "u")
    assert db.cost(lot) == pytest.approx(8)
    assert db.on_hand(lot) == pytest.approx(85)


def test_quantity_left_now_gives_the_same_answer_as_the_total(db):
    p, lot = sold_batch(db)
    BatchOutputDomain.finalize(db.uow, p.uuid, left(quantity=50), "u")
    assert db.cost(lot) == pytest.approx(1000 / 90)
    assert db.on_hand(lot) == pytest.approx(50)


def test_nothing_left_is_a_valid_answer_once_something_was_sold(db):
    p, lot = sold_batch(db)
    BatchOutputDomain.finalize(db.uow, p.uuid, left(quantity=0), "u")
    assert db.on_hand(lot) == pytest.approx(0)
    assert db.cost(lot) == pytest.approx(25)


def test_left_now_is_refused_when_the_batch_made_nothing(db):
    p, _ = sold_batch(db, sold=0)
    with pytest.raises(BadRequestError, match="above zero"):
        BatchOutputDomain.finalize(db.uow, p.uuid, left(quantity=0), "u")


def test_left_now_is_refused_when_the_lot_holds_other_stock(db):
    p, lot = sold_batch(db)
    db.event(lot, "cheese", 20, affect_original=True, cost_per_unit=5, currency="SYP")
    assert BatchOutputDomain.read(db.uow, p.uuid, Currency.SYP).outputs[0].already_left is None
    with pytest.raises(BadRequestError, match="elsewhere"):
        BatchOutputDomain.finalize(db.uow, p.uuid, left(), "u")
    BatchOutputDomain.finalize(db.uow, p.uuid, total(), "u")
    assert db.on_hand(lot) == pytest.approx(70)


def test_products_are_finalized_together_and_share_cost_by_quantity(db):
    p = db.batch({"raw": 500}, {"cheese": 40, "ketchup": 60})
    with pytest.raises(BadRequestError, match="every product"):
        BatchOutputDomain.finalize(db.uow, p.uuid, total(quantity=30), "u")
    BatchOutputDomain.finalize(db.uow, p.uuid, total("cheese", 30) + total("ketchup", 60), "u")
    # ketchup's own output did not change, its cost did
    for m in ("cheese", "ketchup"):
        assert db.cost(db.out_lot(p, m)) == pytest.approx(1000 / 90)


def test_a_product_named_twice_or_not_in_the_batch_is_refused(db):
    p, _ = sold_batch(db)
    for wrong in (total() + total(), total("ketchup"), total() + total("ketchup")):
        with pytest.raises(BadRequestError, match="every product"):
            BatchOutputDomain.finalize(db.uow, p.uuid, wrong, "u")


def test_several_ingredients_keep_their_full_cost(db):
    db.lot("salt-1", "salt", 10, cost=20)
    p = db.batch({"raw": 500, "salt": 10}, {"cheese": 100})
    BatchOutputDomain.finalize(db.uow, p.uuid, total(quantity=80), "u")
    assert db.cost(db.out_lot(p, "cheese")) == pytest.approx(1200 / 80)


@pytest.mark.parametrize("bad", [
    {"quantity": 0}, {"quantity": -1}, {"left_now": -1}, {}, {"quantity": 5, "left_now": 5},
    {"quantity": float("nan")}, {"quantity": float("inf")},
])
def test_impossible_quantities_never_reach_the_batch(bad):
    with pytest.raises((ValidationError, ValueError)):
        ActualOutput(material_uuid="cheese", **bad)


def test_finalizing_nothing_is_refused():
    with pytest.raises(ValidationError):
        BatchOutputFinalize(outputs=[])


def test_less_output_than_already_sold_warns_but_is_allowed(db):
    p, lot = sold_batch(db)
    assert BatchOutputDomain.read(db.uow, p.uuid, Currency.SYP, total(quantity=35)).outputs[0].goes_negative
    BatchOutputDomain.finalize(db.uow, p.uuid, total(quantity=35), "u")
    assert db.on_hand(lot) == pytest.approx(-5)


def test_preview_shows_the_change_and_writes_nothing(db):
    p, lot = sold_batch(db)
    line = BatchOutputDomain.read(db.uow, p.uuid, Currency.SYP, total()).outputs[0]
    assert (line.estimated_quantity, line.already_left, line.new_output) == (100, 40, 90)
    assert line.cost_per_unit == pytest.approx(10)
    assert line.new_cost_per_unit == pytest.approx(11.1111, abs=1e-3)
    assert line.cost_change_of_left == pytest.approx(44.444, abs=1e-2)
    assert not line.goes_negative
    assert db.on_hand(lot) == pytest.approx(60) and db.cost(lot) == pytest.approx(10)
    assert db.s.get(Process, p.uuid).output_status == "estimated"


def test_unknown_ingredient_cost_stays_unknown(db):
    db.lot("salt-1", "salt", 10)
    p = db.batch({"salt": 10}, {"cheese": 100})
    line = BatchOutputDomain.read(db.uow, p.uuid, Currency.SYP, total()).outputs[0]
    assert line.new_cost_per_unit is None and line.cost_change_of_left is None
    BatchOutputDomain.finalize(db.uow, p.uuid, total(), "u")
    assert db.cost(db.out_lot(p, "cheese")) is None


def test_the_estimate_and_every_change_are_kept(db):
    p, _ = sold_batch(db)
    BatchOutputDomain.finalize(db.uow, p.uuid, total(), "ana")
    BatchOutputDomain.reopen(db.uow, p.uuid, "admin")
    BatchOutputDomain.finalize(db.uow, p.uuid, total(quantity=95), "ana")
    db.s.expire_all()
    row = db.s.get(Process, p.uuid)
    assert row.estimated_outputs[0]["quantity"] == 100
    assert [(h["action"], h["by_uuid"], h["outputs"][0]["quantity"]) for h in row.output_history] == [
        ("created", None, 100), ("finalized", "ana", 90), ("reopened", "admin", 90), ("finalized", "ana", 95)]
    assert row.output_status == "final" and row.finalized_by_uuid == "ana" and row.finalized_at


def test_finalizing_twice_needs_a_reopen(db):
    p, _ = sold_batch(db)
    BatchOutputDomain.finalize(db.uow, p.uuid, total(), "u")
    with pytest.raises(BadRequestError, match="already final"):
        BatchOutputDomain.finalize(db.uow, p.uuid, total(quantity=80), "u")


def test_an_open_batch_cannot_be_reopened(db):
    p, _ = sold_batch(db)
    with pytest.raises(BadRequestError, match="already open"):
        BatchOutputDomain.reopen(db.uow, p.uuid, "u")


def test_a_batch_entered_as_final_can_be_corrected_after_a_reopen(db):
    p = db.batch({"raw": 500}, {"cheese": 100}, status="final")
    assert db.s.get(Process, p.uuid).estimated_outputs is None
    BatchOutputDomain.reopen(db.uow, p.uuid, "admin")
    assert db.s.get(Process, p.uuid).estimated_outputs[0]["quantity"] == 100
    BatchOutputDomain.finalize(db.uow, p.uuid, total(quantity=50), "u")
    assert db.cost(db.out_lot(p, "cheese")) == pytest.approx(20)


def test_batch_and_lot_move_together(db):
    p, lot = sold_batch(db)
    BatchOutputDomain.finalize(db.uow, p.uuid, total(), "u")
    db.s.expire_all()
    receipt = db.s.query(InventoryEvent).filter_by(process_uuid=p.uuid, inventory_uuid=lot).one()
    assert receipt.quantity == db.s.get(Process, p.uuid).data["outputs"][0]["quantity"] == 90


def test_a_later_batch_made_from_it_is_recosted_and_marked_estimated(db):
    first = db.batch({"raw": 500}, {"dough": 100})
    second = db.batch({"dough": 50}, {"cheese": 50}, status="final")
    dough, cheese = db.out_lot(first, "dough"), db.out_lot(second, "cheese")
    assert db.cost(cheese) == pytest.approx(10)
    assert estimated_lot_uuids(db.uow) == {dough, cheese}
    BatchOutputDomain.finalize(db.uow, first.uuid, total("dough", 80), "u")
    assert db.cost(cheese) == pytest.approx(12.5)
    assert estimated_lot_uuids(db.uow) == set()


def test_ingredients_are_never_moved(db):
    p, _ = sold_batch(db)
    BatchOutputDomain.finalize(db.uow, p.uuid, total(), "u")
    assert db.on_hand("raw-1") == pytest.approx(0)


def test_another_companys_batch_is_not_found(db):
    p, _ = sold_batch(db)
    db.s.get(Process, p.uuid).account_uuid = OTHER
    db.s.flush()
    for call in (lambda: BatchOutputDomain.finalize(db.uow, p.uuid, total(), "u"),
                 lambda: BatchOutputDomain.reopen(db.uow, p.uuid, "u"),
                 lambda: BatchOutputDomain.read(db.uow, p.uuid, Currency.SYP)):
        with pytest.raises(NotFoundError):
            call()
    assert estimated_lot_uuids(db.uow) == set()


def test_a_posted_count_blocks_later_changes_to_the_batch(db):
    p = db.batch({"raw": 500}, {"cheese": 100}, status="final")
    db.s.add(StockCount(uuid="c", account_uuid="acct-a", warehouse_uuid="w1", status="posted", is_deleted=False))
    db.s.add(StockCountLine(uuid="l", account_uuid="acct-a", stock_count_uuid="c", material_uuid="cheese",
                            counted_quantity=1, counted_at=datetime.utcnow(), is_skipped=False,
                            vehicle_negative=False))
    db.s.flush()
    with pytest.raises(BadRequestError, match="Reverse that stock count"):
        BatchOutputDomain.reopen(db.uow, p.uuid, "u")
    # a reversed count holds nothing any more
    db.s.get(StockCount, "c").status = "reversed"
    BatchOutputDomain.reopen(db.uow, p.uuid, "u")


def test_deleting_a_batch_respects_counts(db):
    p, _ = sold_batch(db, sold=0)
    db.s.add(StockCount(uuid="c", account_uuid="acct-a", warehouse_uuid="w1", status="open", is_deleted=False))
    db.s.add(StockCountLine(uuid="l", account_uuid="acct-a", stock_count_uuid="c", material_uuid="raw",
                            counted_quantity=0, counted_at=datetime.utcnow(), system_quantity=0,
                            vehicle_quantity=0, is_skipped=False, vehicle_negative=False))
    db.s.flush()
    db.s.get(StockCount, "c").status = "posted"
    with pytest.raises(BadRequestError, match="Reverse that stock count"):
        process_domain.ProcessDomain.delete_process(db.uow, p.uuid)
    db.s.get(StockCount, "c").status = "open"
    process_domain.ProcessDomain.delete_process(db.uow, p.uuid)
    # the 500 of ingredients came back after they were counted as used
    assert db.s.get(StockCountLine, "l").system_quantity == 500
    assert db.on_hand("raw-1") == 500
