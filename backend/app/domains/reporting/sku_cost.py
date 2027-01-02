"""SKU cost and margin: what each product costs to make, what it sells for, and
the margin between the two.

Only `product` materials count as SKUs. A SKU's cost is the cost per unit of its
most recent lot whose cost is known, computed by the same lot costing the
inventory screens use (InventoryDomain._lot_cost_and_quantity): a process output
rolls up the cost of the inputs it consumed, a purchased lot takes its purchase
order price, a manual lot its entered cost. A lot whose cost cannot be known
(no costed receipt, or an input with no rate to convert it) is skipped, not read
as free.

Selling price is the average NET invoiced price over the window, taken from the
Sales Summary report so the two never disagree. Margin is (price - cost) / price.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Optional

from app.domains.inventory.domain import InventoryDomain
from app.domains.reporting.receivables import invoice_is_live
from app.domains.reporting.reports import _Money, _col, _iso, _r, build_sales_summary
from app.dto.common_enums import Currency
from app.dto.material import MaterialType
from models.common import (
    CustomerOrderItem,
    Inventory,
    InventoryEvent,
    Invoice,
    InvoiceItem,
    Material,
)

REPORT_ID = "sku-cost-margin"

# The event that brought a lot's stock in names where its cost came from.
SOURCE_LABELS = {
    "process": {"en": "Production", "ar": "إنتاج"},
    "purchase_order": {"en": "Purchase", "ar": "شراء"},
    "manual": {"en": "Manual entry", "ar": "إدخال يدوي"},
    "stock_count": {"en": "Stock count", "ar": "جرد المخزون"},
    "other": {"en": "Other", "ar": "أخرى"},
}
ESTIMATED_LABEL = {"en": "estimated", "ar": "تقديري"}


def _source_label(lot: dict) -> dict:
    """Where the cost came from, said to be an estimate while its batch is not
    measured. In the text, so the Excel and PDF exports carry it too."""
    label = SOURCE_LABELS[lot["source"]]
    return {k: f"{v} ({ESTIMATED_LABEL[k]})" for k, v in label.items()} if lot["estimated"] else label


def margin_pct(price: Optional[float], cost: Optional[float]) -> Optional[float]:
    """Gross margin as a percentage of the selling price, or None when either
    side is unknown or the price is not positive (a margin on a zero price is
    meaningless, not -infinity)."""
    if price is None or cost is None or price <= 0:
        return None
    return round((price - cost) / price * 100, 1)


def change_pct(latest: Optional[float], previous: Optional[float]) -> Optional[float]:
    """Change from the previous lot's cost to the latest, in percent."""
    if latest is None or previous is None or abs(previous) < 1e-9:
        return None
    return round((latest - previous) / previous * 100, 1)


def latest_two_known(lots: list[dict]) -> tuple[Optional[dict], Optional[dict]]:
    """The newest and second-newest lots that have a known cost. `lots` is in
    date order, oldest first."""
    known = [lot for lot in lots if lot["cost"] is not None]
    if not known:
        return None, None
    return known[-1], (known[-2] if len(known) > 1 else None)


def _products(uow, material_uuid: Optional[str] = None):
    q = uow.session.query(Material).filter(
        Material.account_uuid == uow.account_uuid,
        Material.is_deleted.is_(False),
        Material.type == MaterialType.PRODUCT.value,
    )
    if material_uuid:
        q = q.filter(Material.uuid == material_uuid)
    return sorted(q.all(), key=lambda m: (m.name or "").lower())


def _lot_history(uow, material_uuids: list[str], target: Currency) -> dict[str, list[dict]]:
    """Every lot of the given materials, oldest first, each with its cost per
    unit in `target`, its original quantity and what created it."""
    if not material_uuids:
        return {}
    s = uow.session
    acct = uow.account_uuid
    lots = (
        s.query(Inventory)
        .filter(
            Inventory.account_uuid == acct,
            Inventory.is_deleted.is_(False),
            Inventory.material_uuid.in_(material_uuids),
        )
        .order_by(Inventory.created_at.asc())
        .all()
    )
    # the first receipt names the lot's source; one query for all lots
    sources: dict[str, str] = {}
    if lots:
        for inv_uuid, event_type in (
            s.query(InventoryEvent.inventory_uuid, InventoryEvent.event_type)
            .filter(
                InventoryEvent.account_uuid == acct,
                InventoryEvent.is_deleted.is_(False),
                InventoryEvent.affect_original.is_(True),
                InventoryEvent.inventory_uuid.in_([lot.uuid for lot in lots]),
            )
            .order_by(InventoryEvent.created_at.asc())
            .all()
        ):
            sources.setdefault(inv_uuid, event_type)

    ctx = InventoryDomain.new_cost_context(currency=target)
    estimated = InventoryDomain.estimated_lots(uow, ctx)
    out: dict[str, list[dict]] = defaultdict(list)
    for lot in lots:
        cost, original_qty = InventoryDomain._lot_cost_and_quantity(uow=uow, inventory_uuid=lot.uuid, ctx=ctx)
        source = sources.get(lot.uuid)
        out[lot.material_uuid].append({
            "inventory_uuid": lot.uuid,
            "lot_id": lot.lot_id,
            "date": _iso(lot.created_at),
            "cost": None if cost is None else round(float(cost), 4),
            "quantity": round(float(original_qty or 0), 3),
            "source": source if source in SOURCE_LABELS else "other",
            "estimated": lot.uuid in estimated,
        })
    return out


def build_sku_cost_margin(uow, *, date_from: date, date_to: date, target: Currency,
                          customer_uuid=None, category=None) -> dict:
    products = _products(uow)
    ids = [m.uuid for m in products]
    history = _lot_history(uow, ids, target)

    sales = build_sales_summary(
        uow, date_from=date_from, date_to=date_to, target=target,
        customer_uuid=customer_uuid, category=category,
        material_type=MaterialType.PRODUCT.value,
    )
    sold = {r["material_uuid"]: r for r in sales["rows"]}

    rows = []
    for m in products:
        latest, previous = latest_two_known(history.get(m.uuid, []))
        cost = latest["cost"] if latest else None
        s = sold.get(m.uuid)
        avg_price = s["avg_price"] if s and s["quantity"] else None
        rows.append({
            "material_uuid": m.uuid,
            "material": m.name,
            "sku": m.sku,
            "unit": m.measure_unit,
            "lots": len(history.get(m.uuid, [])),
            "cost_date": latest["date"] if latest else None,
            "cost_source": _source_label(latest) if latest else None,
            "cost_is_estimated": bool(latest and latest["estimated"]),
            "latest_cost": None if cost is None else _r(cost),
            "previous_cost": _r(previous["cost"]) if previous else None,
            "cost_change": change_pct(cost, previous["cost"] if previous else None),
            "quantity_sold": s["quantity"] if s else 0,
            "avg_price": avg_price,
            "margin_avg": margin_pct(avg_price, cost),
        })

    return {
        "report": REPORT_ID,
        "target_currency": target.value,
        "filters": {"from": date_from.isoformat(), "to": date_to.isoformat(),
                    "customer_uuid": customer_uuid, "category": category},
        "columns": [
            _col("material", "text", "Product", "المنتج"),
            _col("sku", "text", "SKU", "رمز المادة"),
            _col("unit", "text", "Unit", "الوحدة"),
            _col("cost_date", "date", "Latest lot", "آخر دفعة"),
            _col("cost_source", "text", "Cost from", "مصدر التكلفة"),
            _col("latest_cost", "money", "Cost / unit", "التكلفة / وحدة"),
            _col("previous_cost", "money", "Previous cost", "التكلفة السابقة"),
            _col("cost_change", "pct", "Cost change", "تغير التكلفة"),
            _col("quantity_sold", "number", "Qty sold", "الكمية المباعة"),
            _col("avg_price", "money", "Avg. selling price", "متوسط سعر البيع"),
            _col("margin_avg", "pct", "Margin at avg. price", "الهامش بمتوسط السعر"),
        ],
        "rows": rows,
        # per-SKU figures in different units do not add up; no totals row
        "totals": {},
        "unconverted": sales["unconverted"],
    }


def build_sku_cost_history(uow, *, material_uuid: str, target: Currency, months: int = 24) -> Optional[dict]:
    """One SKU's lot costs over time, and its average net selling price per
    month, for the history chart. None if the material is not a product of this
    tenant."""
    products = _products(uow, material_uuid)
    if not products:
        return None
    m = products[0]
    lots = _lot_history(uow, [m.uuid], target).get(m.uuid, [])

    today = datetime.utcnow().date()
    start = (today.replace(day=1) - timedelta(days=31 * (months - 1))).replace(day=1)
    money = _Money(uow, target)
    lines = (
        uow.session.query(Invoice.created_at, Invoice.currency, InvoiceItem.price_per_unit,
                          CustomerOrderItem.quantity)
        .join(Invoice, Invoice.uuid == InvoiceItem.invoice_uuid)
        .join(CustomerOrderItem, CustomerOrderItem.uuid == InvoiceItem.customer_order_item_uuid)
        .filter(
            InvoiceItem.account_uuid == uow.account_uuid,
            Invoice.account_uuid == uow.account_uuid,
            CustomerOrderItem.account_uuid == uow.account_uuid,
            InvoiceItem.is_deleted.is_(False),
            invoice_is_live(),
            CustomerOrderItem.material_uuid == m.uuid,
            Invoice.created_at >= datetime.combine(start, time.min),
        )
        .all()
    )
    # gross invoiced price per month (notes are left to the summary table: a
    # note raised months later would otherwise move an old month's price)
    by_month: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for created_at, currency, price, qty in lines:
        v = money(float(price) * float(qty or 0), currency, created_at)
        if v is None or not qty:
            continue
        key = created_at.strftime("%Y-%m")
        by_month[key][0] += v
        by_month[key][1] += float(qty)
    sales = [
        {"month": k, "avg_price": _r(v / q), "quantity": round(q, 3)}
        for k, (v, q) in sorted(by_month.items()) if q
    ]
    return {
        "material_uuid": m.uuid,
        "material": m.name,
        "sku": m.sku,
        "unit": m.measure_unit,
        "target_currency": target.value,
        "lots": [{**lot, "source_label": _source_label(lot)} for lot in lots],
        "sales": sales,
        "unconverted": money.disclosure(),
    }
