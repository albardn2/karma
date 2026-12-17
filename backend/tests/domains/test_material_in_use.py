"""When a material counts as in use (real query, real SQLite).

In use means something live depends on it: a customer order line on an order
that is not deleted, stock in a warehouse lot or on a van, or a purchase line
not yet received. While in use, its unit and type are frozen and it cannot be
deleted. Finished history (deleted orders, received purchases, emptied lots)
does not count.
"""
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.adapters.repositories.material_repository import MaterialRepository
from app.adapters.repositories.pricing_repository import PricingRepository
from app.domains.material.domain import MaterialDomain
from app.dto.material import MaterialUpdate
from app.entrypoint.routes.common.errors import BadRequestError
from models.common import (
    CustomerOrder,
    CustomerOrderItem,
    Inventory,
    InventoryEvent,
    Material,
    Pricing,
    PurchaseOrder,
    PurchaseOrderItem,
    VehicleInventory,
    VehicleInventoryEvent,
)

ACCOUNT = "acct-a"
OTHER_ACCOUNT = "acct-b"
MATERIAL = "mat-1"
TABLES = (Material, Pricing, CustomerOrder, CustomerOrderItem, Inventory, InventoryEvent,
          VehicleInventory, VehicleInventoryEvent, PurchaseOrder, PurchaseOrderItem)


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    for model in TABLES:
        model.__table__.create(engine)
    session = sessionmaker(bind=engine)()
    session.add(Material(uuid=MATERIAL, account_uuid=ACCOUNT, name="Peanuts", sku="PNT-1",
                         type="raw_material", measure_unit="kg", is_deleted=False,
                         created_at=datetime(2026, 7, 1)))
    session.commit()
    yield session
    session.close()


def _uow(session):
    return SimpleNamespace(
        session=session,
        account_uuid=ACCOUNT,
        material_repository=MaterialRepository(session=session, account_uuid=ACCOUNT),
        pricing_repository=PricingRepository(session=session, account_uuid=ACCOUNT),
    )


def _order_line(session, order_deleted=False, line_deleted=False):
    session.add(CustomerOrder(uuid="co-1", account_uuid=ACCOUNT, customer_uuid="c-1",
                              is_deleted=order_deleted))
    session.add(CustomerOrderItem(uuid="coi-1", account_uuid=ACCOUNT, customer_order_uuid="co-1",
                                  material_uuid=MATERIAL, quantity=3, unit="kg",
                                  is_deleted=line_deleted))
    session.commit()


def _lot(session, quantities, account_uuid=ACCOUNT):
    session.add(Inventory(uuid="lot-1", account_uuid=account_uuid, material_uuid=MATERIAL,
                          warehouse_uuid="wh-1", lot_id="lot-1", unit="kg", is_deleted=False))
    for i, qty in enumerate(quantities):
        session.add(InventoryEvent(uuid=f"ev-{i}", account_uuid=account_uuid,
                                   inventory_uuid="lot-1", material_uuid=MATERIAL,
                                   event_type="manual", quantity=qty, is_deleted=False,
                                   affect_original=(i == 0)))
    session.commit()


def _van(session, quantities):
    session.add(VehicleInventory(uuid="van-inv-1", account_uuid=ACCOUNT, vehicle_uuid="van-1",
                                 material_uuid=MATERIAL, is_deleted=False))
    for i, qty in enumerate(quantities):
        session.add(VehicleInventoryEvent(uuid=f"van-ev-{i}", account_uuid=ACCOUNT,
                                          vehicle_inventory_uuid="van-inv-1",
                                          material_uuid=MATERIAL, event_type="manual",
                                          quantity=qty, is_deleted=False))
    session.commit()


def _po_line(session, is_fulfilled):
    session.add(PurchaseOrder(uuid="po-1", account_uuid=ACCOUNT, vendor_uuid="v-1",
                              currency="SYP", is_deleted=False))
    session.add(PurchaseOrderItem(uuid="poi-1", account_uuid=ACCOUNT, purchase_order_uuid="po-1",
                                  material_uuid=MATERIAL, quantity=10, price_per_unit=5.0,
                                  currency="SYP", unit="kg", is_fulfilled=is_fulfilled,
                                  is_deleted=False))
    session.commit()


def _price(session):
    session.add(Pricing(uuid="price-1", account_uuid=ACCOUNT, material_uuid=MATERIAL,
                        price_per_unit=7.0, currency="SYP", is_deleted=False))
    session.commit()


def _material(session):
    return session.get(Material, MATERIAL)


def _finished_history(session):
    """Everything a sold-out material leaves behind once its orders are gone."""
    _order_line(session, order_deleted=True)
    _lot(session, [10, -4, -6])
    _po_line(session, is_fulfilled=True)
    _price(session)


def test_a_material_with_only_finished_history_is_not_in_use(session):
    _finished_history(session)

    assert MaterialDomain.in_use_reasons(_uow(session), _material(session)) == []


@pytest.mark.parametrize("setup, reason", [
    (lambda s: _order_line(s), "customer order line"),
    (lambda s: _lot(s, [10, -4]), "warehouse lot"),
    (lambda s: _lot(s, [0, -3]), "warehouse lot"),
    (lambda s: _van(s, [5]), "vehicle"),
    (lambda s: _po_line(s, is_fulfilled=False), "purchase order line"),
], ids=["open-order-line", "stock-in-warehouse", "negative-lot", "stock-on-a-van",
        "unreceived-purchase"])
def test_a_material_with_something_live_is_in_use(session, setup, reason):
    setup(session)

    reasons = MaterialDomain.in_use_reasons(_uow(session), _material(session))

    assert len(reasons) == 1 and reason in reasons[0], reasons


def test_a_deleted_line_on_a_live_order_does_not_count(session):
    _order_line(session, line_deleted=True)

    assert MaterialDomain.in_use_reasons(_uow(session), _material(session)) == []


def test_another_companys_stock_does_not_count(session):
    _lot(session, [25], account_uuid=OTHER_ACCOUNT)

    assert MaterialDomain.in_use_reasons(_uow(session), _material(session)) == []


def test_deleting_a_material_with_finished_history_also_retires_its_prices(session):
    _finished_history(session)

    MaterialDomain.delete_material(_uow(session), MATERIAL)

    assert _material(session).is_deleted is True
    assert session.get(Pricing, "price-1").is_deleted is True, "a deleted material's price must leave the price list"


def test_deleting_a_material_on_an_open_order_is_refused(session):
    _order_line(session)

    with pytest.raises(BadRequestError, match="cannot be deleted while it is on 1 customer order line"):
        MaterialDomain.delete_material(_uow(session), MATERIAL)
    assert _material(session).is_deleted is False


def test_the_unit_can_change_once_only_finished_history_is_left(session):
    _finished_history(session)

    dto = MaterialDomain.update_material(_uow(session), MATERIAL, MaterialUpdate(measure_unit="liters"))

    assert dto.measure_unit.value == "liters"
