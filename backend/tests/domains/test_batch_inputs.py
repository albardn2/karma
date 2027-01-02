"""Correcting a batch's ingredients while finalizing its output."""
from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domains.process import domain as process_domain
from app.domains.process.output import BatchOutputDomain
from app.dto.batch_output import ActualInput, ActualOutput
from app.dto.common_enums import Currency
from app.entrypoint.routes.common.errors import BadRequestError
from models.common import Inventory, InventoryEvent, Process, StockCount, StockCountLine
from tests.domains.stock_db import Stock


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(process_domain.time, "sleep", lambda _s: None)
    stock = Stock()
    stock.lot("raw-1", "raw", 500, cost=2)
    yield stock
    stock.close()


OUT = [ActualOutput(material_uuid="cheese", quantity=100)]


def used(**by_material):
    return [ActualInput(material_uuid=m, quantity=q) for m, q in by_material.items()]


def drawn(db, process_uuid):
    """{lot: quantity} the batch's live stock events take from each ingredient lot."""
    db.s.expire_all()
    rows = db.s.query(InventoryEvent).filter_by(process_uuid=process_uuid, affect_original=False,
                                                is_deleted=False).all()
    out = {}
    for e in rows:
        out[e.inventory_uuid] = out.get(e.inventory_uuid, 0) - e.quantity
    return out


def test_more_ingredient_takes_more_stock_and_raises_the_cost(db):
    p = db.batch({"raw": 400}, {"cheese": 100})
    BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=450))
    assert db.on_hand("raw-1") == pytest.approx(50)
    assert db.cost(db.out_lot(p, "cheese")) == pytest.approx(900 / 100)


def test_less_ingredient_gives_stock_back_and_lowers_the_cost(db):
    p = db.batch({"raw": 400}, {"cheese": 100})
    BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=300))
    assert db.on_hand("raw-1") == pytest.approx(200)
    assert db.cost(db.out_lot(p, "cheese")) == pytest.approx(6)


def test_the_batch_record_and_the_stock_events_agree(db):
    p = db.batch({"raw": 400}, {"cheese": 100})
    BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=450))
    db.s.expire_all()
    inputs = db.s.get(Process, p.uuid).data["inputs"]
    assert {i["inventory_uuid"]: i["quantity"] for i in inputs} == drawn(db, p.uuid) == {"raw-1": 450}


def test_more_than_its_lot_holds_comes_from_the_next_oldest_lot(db):
    db.lot("raw-2", "raw", 100, cost=4)
    p = db.batch({"raw": 500}, {"cheese": 100})
    BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=550))
    assert drawn(db, p.uuid) == {"raw-1": 500, "raw-2": 50}
    assert db.cost(db.out_lot(p, "cheese")) == pytest.approx((1000 + 200) / 100)
    # booked when the batch was made, not when it was finalized
    extra = db.s.query(InventoryEvent).filter_by(process_uuid=p.uuid, inventory_uuid="raw-2").one()
    assert extra.created_at == db.s.get(Process, p.uuid).created_at


def test_less_is_given_back_to_the_lot_drawn_last(db):
    db.lot("raw-2", "raw", 100, cost=4)
    p = db.batch({"raw": 550}, {"cheese": 100})
    BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=520))
    assert drawn(db, p.uuid) == {"raw-1": 500, "raw-2": 20}
    assert db.on_hand("raw-2") == pytest.approx(80)


def test_stock_received_after_the_batch_cannot_have_gone_into_it(db):
    p = db.batch({"raw": 500}, {"cheese": 100})
    db.lot("raw-late", "raw", 100, cost=4)
    db.s.get(Inventory, "raw-late").created_at = datetime.utcnow() + timedelta(days=1)
    db.s.flush()
    line = BatchOutputDomain.read(db.uow, p.uuid, Currency.SYP).inputs[0]
    assert (line.recorded_quantity, line.max_quantity) == (500, 500)
    with pytest.raises(BadRequestError, match="At most 500 kg of Raw"):
        BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=510))
    assert db.on_hand("raw-late") == pytest.approx(100)


def test_an_ingredient_that_was_not_used_at_all_is_dropped(db):
    db.lot("salt-1", "salt", 10, cost=20)
    p = db.batch({"raw": 500, "salt": 10}, {"cheese": 100})
    BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(salt=0))
    assert db.on_hand("salt-1") == pytest.approx(10)
    assert drawn(db, p.uuid) == {"raw-1": 500}
    assert [i["material_uuid"] for i in db.s.get(Process, p.uuid).data["inputs"]] == ["raw"]
    assert db.cost(db.out_lot(p, "cheese")) == pytest.approx(10)


def test_a_batch_keeps_at_least_one_ingredient(db):
    p = db.batch({"raw": 500}, {"cheese": 100})
    with pytest.raises(BadRequestError, match="at least one ingredient"):
        BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=0))


def test_only_the_batchs_own_ingredients_once_each(db):
    p = db.batch({"raw": 500}, {"cheese": 100})
    with pytest.raises(BadRequestError, match="already uses"):
        BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(salt=1))
    with pytest.raises(BadRequestError, match="once"):
        BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=1) + used(raw=2))


@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf")])
def test_impossible_ingredient_quantities_never_reach_the_batch(bad):
    with pytest.raises(ValidationError):
        ActualInput(material_uuid="raw", quantity=bad)


def test_ingredients_left_out_keep_their_rows_exactly(db):
    p = db.batch({"raw": 500}, {"cheese": 100})
    before = [dict(i) for i in db.s.get(Process, p.uuid).data["inputs"]]
    BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=500))
    db.s.expire_all()
    assert [{k: i[k] for k in ("material_uuid", "inventory_uuid", "quantity")}
            for i in db.s.get(Process, p.uuid).data["inputs"]] == \
        [{k: i[k] for k in ("material_uuid", "inventory_uuid", "quantity")} for i in before]
    assert db.on_hand("raw-1") == pytest.approx(0)


def test_preview_shows_the_ingredient_change_and_writes_nothing(db):
    p = db.batch({"raw": 400}, {"cheese": 100})
    read = BatchOutputDomain.read(db.uow, p.uuid, Currency.SYP, OUT, used(raw=450))
    line = read.inputs[0]
    assert (line.material_name, line.recorded_quantity, line.max_quantity, line.new_quantity) == \
        ("Raw", 400, 500, 450)
    assert read.outputs[0].new_cost_per_unit == pytest.approx(9)
    assert db.on_hand("raw-1") == pytest.approx(100)
    assert drawn(db, p.uuid) == {"raw-1": 400}


def test_an_open_count_sees_the_corrected_ingredient(db):
    p = db.batch({"raw": 400}, {"cheese": 100})
    db.s.add(StockCount(uuid="c", account_uuid="acct-a", warehouse_uuid="w1", status="open", is_deleted=False))
    db.s.add(StockCountLine(uuid="l", account_uuid="acct-a", stock_count_uuid="c", material_uuid="raw",
                            counted_quantity=100, counted_at=datetime.utcnow(), system_quantity=100,
                            vehicle_quantity=0, is_skipped=False, vehicle_negative=False))
    db.s.flush()
    BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=450))
    assert db.s.get(StockCountLine, "l").system_quantity == pytest.approx(50)


def test_a_posted_count_of_the_ingredient_blocks_changing_it(db):
    p = db.batch({"raw": 400}, {"cheese": 100})
    db.s.add(StockCount(uuid="c", account_uuid="acct-a", warehouse_uuid="w1", status="posted", is_deleted=False))
    db.s.add(StockCountLine(uuid="l", account_uuid="acct-a", stock_count_uuid="c", material_uuid="raw",
                            counted_quantity=100, counted_at=datetime.utcnow(), is_skipped=False,
                            vehicle_negative=False))
    db.s.flush()
    with pytest.raises(BadRequestError, match="Reverse that stock count"):
        BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=450))
    # leaving the ingredient alone is still fine
    BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u")


def test_history_keeps_the_ingredients_too(db):
    p = db.batch({"raw": 400}, {"cheese": 100})
    BatchOutputDomain.finalize(db.uow, p.uuid, OUT, "u", used(raw=450))
    db.s.expire_all()
    history = db.s.get(Process, p.uuid).output_history
    assert [h["inputs"][0]["quantity"] for h in history] == [400, 450]
