"""Reports skip an invoice whose order was deleted (real queries, real SQLite).

Orders deleted before 2026-07-16 left their invoice, its lines and its payments
live, so every report has to look at the order as well as the invoice.
"""
import re
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import app.domains.reporting as reporting
from app.domains.reporting import income_statement, sku_cost
from app.domains.reporting.receivables import last_payment_dates, load_items
from app.domains.reporting.reports import build_sales_summary
from app.dto.common_enums import Currency
from models.common import (
    CreditNoteItem, CustomerOrder, CustomerOrderItem, DebitNoteItem, Inventory,
    InventoryEvent, Invoice, InvoiceItem, Material, Payment, Payout,
)

ACCOUNT = "acct-a"
DAY = datetime(2026, 7, 1, 12)
AS_OF = date(2026, 7, 31)
TABLES = (Material, CustomerOrder, CustomerOrderItem, Invoice, InvoiceItem, Payment,
          Payout, DebitNoteItem, CreditNoteItem, Inventory, InventoryEvent)


@pytest.fixture
def uow():
    engine = create_engine("sqlite://")
    for model in TABLES:
        model.__table__.create(engine)
    s = sessionmaker(bind=engine)()
    # by hand: the real table has a PostGIS column, which SQLite cannot create
    s.execute(text("CREATE TABLE customer (uuid TEXT, account_uuid TEXT, category TEXT)"))
    s.add(Material(uuid="m", account_uuid=ACCOUNT, name="Peanuts", sku="P", type="product",
                   measure_unit="kg", is_deleted=False, created_at=DAY))
    # same customer, same shape: only the order's is_deleted differs
    for key, price, order_deleted in (("live", 10, False), ("gone", 99, True)):
        common = dict(account_uuid=ACCOUNT, created_at=DAY, is_deleted=False)
        s.add(CustomerOrder(uuid=f"o-{key}", customer_uuid=f"c-{key}",
                            **{**common, "is_deleted": order_deleted}))
        s.add(CustomerOrderItem(uuid=f"oi-{key}", customer_order_uuid=f"o-{key}", material_uuid="m",
                                quantity=2, unit="kg", **common))
        s.add(Invoice(uuid=f"i-{key}", invoice_number=price, customer_uuid=f"c-{key}",
                      customer_order_uuid=f"o-{key}", currency="USD", **common))
        s.add(InvoiceItem(uuid=f"ii-{key}", invoice_uuid=f"i-{key}", customer_order_item_uuid=f"oi-{key}",
                          price_per_unit=price, unit="kg", **common))
        s.add(Payment(uuid=f"p-{key}", invoice_uuid=f"i-{key}", amount=5, currency="USD",
                      payment_method="cash", financial_account_uuid="f", **common))
        s.add(DebitNoteItem(uuid=f"d-{key}", invoice_item_uuid=f"ii-{key}", customer_uuid=f"c-{key}",
                            amount=price, currency="USD", **common))
    s.commit()
    yield SimpleNamespace(session=s, account_uuid=ACCOUNT)
    s.close()


def test_receivables(uow):
    assert [i.uuid for i in load_items(uow, AS_OF)] == ["i-live"]
    assert set(last_payment_dates(uow, AS_OF)) == {"c-live"}


def test_sales_summary(uow):
    out = build_sales_summary(uow, date_from=date(2026, 7, 1), date_to=AS_OF, target=Currency.USD)
    assert out["totals"]["sales"] == 20


def test_sku_price_history(uow, monkeypatch):
    monkeypatch.setattr(sku_cost, "_lot_history", lambda *a, **k: {})
    out = sku_cost.build_sku_cost_history(uow, material_uuid="m", target=Currency.USD, months=600)
    assert [(r["avg_price"], r["quantity"]) for r in out["sales"]] == [(10, 2)]


def test_debit_note_follows_its_invoice(uow):
    added = []
    buckets = SimpleNamespace(add_dated=lambda line, at, v, child: added.append(v), periods_of=lambda at: [])
    income_statement._debit_notes(uow, buckets, lambda v, ccy, at: v, datetime(2026, 7, 1), datetime(2026, 8, 1))
    assert added == [10]


def test_reports_never_check_the_invoice_alone():
    # one occurrence: inside invoice_is_live itself
    found = [p.name for p in Path(reporting.__file__).parent.glob("*.py")
             for _ in re.findall(r"Invoice\.is_deleted", p.read_text(encoding="utf-8"))]
    assert found == ["receivables.py"]
