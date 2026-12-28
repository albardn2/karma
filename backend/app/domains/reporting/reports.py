"""The Reporting & Analytics reports (the SKU cost report lives in sku_cost.py).

Each `build_*` returns one JSON-ready dict with the same shape, so the web table
and the Excel export read it the same way:

  {"report": id, "target_currency": "USD", "filters": {...},
   "columns": [{"key", "kind", "label": {"en", "ar"}}],
   "rows": [{...}], "totals": {...}, "unconverted": {...}}

Money is restated into one reporting currency (the user's choice). Receivables
convert at the AS-OF day's rate: an open balance is worth what it is worth on
that day, not what the invoice was worth when it was raised. Sales convert at
each invoice's own day, the same rule the revenue dashboards follow. An amount
with no usable rate is left out of every total and reported under
`unconverted`, per currency, rather than guessed (see CurrencyConverter).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy import func

from app.domains.exchange_rate.converter import CurrencyConverter
from app.domains.reporting.receivables import (
    KIND_CREDIT_NOTE,
    KIND_DEBIT_NOTE,
    KIND_INVOICE,
    customer_display_name,
    invoice_is_live,
    last_payment_dates,
    load_customers,
    load_items,
)
from app.dto.common_enums import Currency
from models.common import (
    MONEY_TOLERANCE,
    Customer,
    CustomerOrder,
    CustomerOrderItem,
    Invoice,
    InvoiceItem,
    Material,
)

# Aging counts days from the INVOICE date (not the due date): many invoices
# here carry no due date at all, and the business reads debt by its age.
AGING_BUCKETS = [
    ("b0_30", 0, 30),
    ("b31_60", 31, 60),
    ("b61_90", 61, 90),
    ("b91_120", 91, 120),
    ("b120_plus", 121, None),
]


def bucket_for(days: int) -> str:
    for key, lo, hi in AGING_BUCKETS:
        if days >= lo and (hi is None or days <= hi):
            return key
    return AGING_BUCKETS[0][0]


def _col(key, kind, en, ar):
    return {"key": key, "kind": kind, "label": {"en": en, "ar": ar}}


_BUCKET_COLS = [
    _col("b0_30", "money", "0–30 days", "0–30 يومًا"),
    _col("b31_60", "money", "31–60 days", "31–60 يومًا"),
    _col("b61_90", "money", "61–90 days", "61–90 يومًا"),
    _col("b91_120", "money", "91–120 days", "91–120 يومًا"),
    _col("b120_plus", "money", "Over 120 days", "أكثر من 120 يومًا"),
]

KIND_LABELS = {
    KIND_INVOICE: {"en": "Invoice", "ar": "فاتورة"},
    KIND_DEBIT_NOTE: {"en": "Debit note", "ar": "إشعار مدين"},
    KIND_CREDIT_NOTE: {"en": "Credit note", "ar": "إشعار دائن"},
}


def _r(v: float) -> float:
    return round(v + 0.0, 2)


def _iso(d) -> Optional[str]:
    if d is None:
        return None
    return (d.date() if isinstance(d, datetime) else d).isoformat()


class _Money:
    """Convert and keep track of what could not be converted."""

    def __init__(self, uow, target: Currency):
        self.conv = CurrencyConverter(uow, target)
        self.unconverted: dict[str, float] = defaultdict(float)
        self.unconverted_count = 0

    def __call__(self, amount: float, currency: str, on) -> Optional[float]:
        v = self.conv.convert(amount, currency, on)
        if v is None:
            self.unconverted[currency or "?"] += amount
            self.unconverted_count += 1
        return v

    def disclosure(self) -> dict:
        return {
            "count": self.unconverted_count,
            "by_currency": {k: _r(v) for k, v in self.unconverted.items()},
        }


def _customer_filter(customers, customer_uuid=None, category=None) -> Optional[set[str]]:
    if not customer_uuid and not category:
        return None
    return {
        u for u, c in customers.items()
        if (not customer_uuid or u == customer_uuid)
        and (not category or c.category == category)
    }


# --------------------------------------------------------------------------- #
# 1. Aging receivables (open items, buckets by invoice date)
# --------------------------------------------------------------------------- #

def build_aging(uow, *, as_of: date, target: Currency, customer_uuid=None, category=None) -> dict:
    customers = load_customers(uow)
    scope = _customer_filter(customers, customer_uuid, category)
    money = _Money(uow, target)

    per_cust: dict[str, dict] = {}
    for it in load_items(uow, as_of, scope):
        if not it.is_open:
            continue
        v = money(it.open_amount, it.currency, as_of)
        if v is None:
            continue
        row = per_cust.setdefault(it.customer_uuid, {
            "customer_uuid": it.customer_uuid,
            "customer": customers.get(it.customer_uuid).name if it.customer_uuid in customers else "",
            "category": category_label(customers[it.customer_uuid].category if it.customer_uuid in customers else ""),
            "open_items": 0,
            **{k: 0.0 for k, _, _ in AGING_BUCKETS},
            "total": 0.0,
        })
        row[bucket_for(it.days_outstanding(as_of))] += v
        row["total"] += v
        row["open_items"] += 1

    rows = [r for r in per_cust.values() if abs(r["total"]) > MONEY_TOLERANCE or r["open_items"]]
    rows.sort(key=lambda r: -r["total"])
    money_keys = [k for k, _, _ in AGING_BUCKETS] + ["total"]
    for r in rows:
        for k in money_keys:
            r[k] = _r(r[k])
    totals = {k: _r(sum(r[k] for r in rows)) for k in money_keys}
    totals["open_items"] = sum(r["open_items"] for r in rows)

    return {
        "report": "aging-receivables",
        "target_currency": target.value,
        "filters": {"as_of": as_of.isoformat(), "customer_uuid": customer_uuid, "category": category},
        "columns": [
            _col("customer", "text", "Customer", "العميل"),
            _col("category", "text", "Category", "الفئة"),
            _col("open_items", "int", "Open items", "البنود المفتوحة"),
            *_BUCKET_COLS,
            _col("total", "money", "Total", "الإجمالي"),
        ],
        "rows": rows,
        "totals": totals,
        "unconverted": money.disclosure(),
    }


# --------------------------------------------------------------------------- #
# 2. Customer balance summary
# --------------------------------------------------------------------------- #

def build_customer_balances(uow, *, as_of: date, target: Currency, customer_uuid=None,
                            category=None, include_zero=False) -> dict:
    customers = load_customers(uow)
    scope = _customer_filter(customers, customer_uuid, category)
    money = _Money(uow, target)
    last_paid = last_payment_dates(uow, as_of)

    per_cust: dict[str, dict] = {}
    for it in load_items(uow, as_of, scope):
        info = customers.get(it.customer_uuid)
        row = per_cust.setdefault(it.customer_uuid, {
            "customer_uuid": it.customer_uuid,
            "customer": info.name if info else "",
            "category": category_label(info.category if info else ""),
            "phone": info.phone if info else "",
            "charges": 0.0, "credits": 0.0, "payments": 0.0, "refunds": 0.0, "balance": 0.0,
            "open_items": 0, "oldest_open": None,
            "last_payment": _iso(last_paid.get(it.customer_uuid)),
        })
        orig = money(it.original, it.currency, as_of)
        settled = money(it.settled, it.currency, as_of)
        if orig is None or settled is None:
            continue
        if it.kind == KIND_CREDIT_NOTE:
            # both negative on a credit note: credit given, refund paid out
            row["credits"] += -orig
            row["refunds"] += -settled
        else:
            row["charges"] += orig
            row["payments"] += settled
        row["balance"] += orig - settled
        if it.is_open:
            row["open_items"] += 1
            d = it.date.date()
            if row["oldest_open"] is None or d.isoformat() < row["oldest_open"]:
                row["oldest_open"] = d.isoformat()

    money_keys = ["charges", "credits", "payments", "refunds", "balance"]
    rows = []
    for r in per_cust.values():
        for k in money_keys:
            r[k] = _r(r[k])
        if include_zero or abs(r["balance"]) > MONEY_TOLERANCE:
            rows.append(r)
    rows.sort(key=lambda r: -r["balance"])
    totals = {k: _r(sum(r[k] for r in rows)) for k in money_keys}
    totals["open_items"] = sum(r["open_items"] for r in rows)

    return {
        "report": "customer-balances",
        "target_currency": target.value,
        "filters": {"as_of": as_of.isoformat(), "customer_uuid": customer_uuid,
                    "category": category, "include_zero": include_zero},
        "columns": [
            _col("customer", "text", "Customer", "العميل"),
            _col("category", "text", "Category", "الفئة"),
            _col("phone", "text", "Phone", "الهاتف"),
            _col("charges", "money", "Invoiced & debits", "الفواتير والإشعارات المدينة"),
            _col("credits", "money", "Credit notes", "الإشعارات الدائنة"),
            _col("payments", "money", "Payments received", "المدفوعات المستلمة"),
            _col("refunds", "money", "Refunds paid", "المبالغ المستردة"),
            _col("balance", "money", "Balance", "الرصيد"),
            _col("open_items", "int", "Open items", "البنود المفتوحة"),
            _col("oldest_open", "date", "Oldest open item", "أقدم بند مفتوح"),
            _col("last_payment", "date", "Last payment", "آخر دفعة"),
        ],
        "rows": rows,
        "totals": totals,
        "unconverted": money.disclosure(),
    }


# --------------------------------------------------------------------------- #
# 3. Open receivables detail
# --------------------------------------------------------------------------- #

def format_order_items(lines) -> str:
    """`lines` = (material name, quantity, unit); one short string, by name, e.g.
    "Rice × 10 kg, Sugar × 5 bag"."""
    parts = []
    for name, qty, unit in sorted(lines, key=lambda l: ((l[0] or "").lower(), l[2] or "")):
        q = f"{qty:g}" if isinstance(qty, float) else str(qty)
        parts.append(f"{name or '?'} × {q}{' ' + unit if unit else ''}")
    return ", ".join(parts)


def load_invoice_orders(uow, invoice_uuids) -> dict[str, dict]:
    """The customer order behind each invoice: its date and what was ordered.
    Two queries however many invoices; raw session queries name account_uuid
    themselves (they bypass tenant scoping)."""
    if not invoice_uuids:
        return {}
    s = uow.session
    acct = uow.account_uuid
    heads = (
        s.query(Invoice.uuid, CustomerOrder.uuid, CustomerOrder.created_at, CustomerOrder.notes)
        .join(CustomerOrder, CustomerOrder.uuid == Invoice.customer_order_uuid)
        .filter(
            Invoice.account_uuid == acct,
            CustomerOrder.account_uuid == acct,
            Invoice.uuid.in_(list(invoice_uuids)),
        )
        .all()
    )
    order_ids = {h[1] for h in heads}
    lines: dict[str, list] = defaultdict(list)
    if order_ids:
        for order_uuid, name, qty, unit in (
            s.query(CustomerOrderItem.customer_order_uuid, Material.name,
                    CustomerOrderItem.quantity, CustomerOrderItem.unit)
            .join(Material, Material.uuid == CustomerOrderItem.material_uuid)
            .filter(
                CustomerOrderItem.account_uuid == acct,
                CustomerOrderItem.is_deleted.is_(False),
                CustomerOrderItem.customer_order_uuid.in_(order_ids),
            )
            .all()
        ):
            lines[order_uuid].append((name, qty, unit))
    return {
        inv_uuid: {
            "order_uuid": order_uuid,
            "order_date": _iso(created_at),
            "order_items": format_order_items(lines.get(order_uuid, [])) or None,
            "order_notes": (notes or "").strip() or None,
        }
        for inv_uuid, order_uuid, created_at, notes in heads
    }


def build_open_receivables(uow, *, as_of: date, target: Currency, customer_uuid=None,
                           category=None, min_days: int = 0) -> dict:
    customers = load_customers(uow)
    scope = _customer_filter(customers, customer_uuid, category)
    money = _Money(uow, target)

    rows = []
    for it in load_items(uow, as_of, scope):
        if not it.is_open:
            continue
        days = it.days_outstanding(as_of)
        if days < min_days:
            continue
        info = customers.get(it.customer_uuid)
        converted = money(it.open_amount, it.currency, as_of)
        rows.append({
            "uuid": it.uuid,
            "customer_uuid": it.customer_uuid,
            "customer": info.name if info else "",
            "category": category_label(info.category if info else ""),
            "kind": it.kind,
            "kind_label": KIND_LABELS[it.kind],
            "number": it.number,
            "date": _iso(it.date),
            "due_date": _iso(it.due_date),
            "days": days,
            "bucket": bucket_for(days),
            "currency": it.currency,
            "original": _r(it.original),
            "settled": _r(it.settled),
            "open": _r(it.open_amount),
            "open_converted": None if converted is None else _r(converted),
        })
    # Standalone notes have no order: their order columns stay empty.
    orders = load_invoice_orders(uow, [r["uuid"] for r in rows if r["kind"] == KIND_INVOICE])
    _no_order = {"order_uuid": None, "order_date": None, "order_items": None, "order_notes": None}
    for r in rows:
        r.update(orders.get(r["uuid"], _no_order))
    rows.sort(key=lambda r: (r["customer"].lower(), r["date"] or ""))

    open_by_ccy: dict[str, float] = defaultdict(float)
    for r in rows:
        open_by_ccy[r["currency"]] += r["open"]
    totals = {
        "open_converted": _r(sum(r["open_converted"] or 0 for r in rows)),
        "count": len(rows),
        "open_by_currency": {k: _r(v) for k, v in open_by_ccy.items()},
    }

    return {
        "report": "open-receivables",
        "target_currency": target.value,
        "filters": {"as_of": as_of.isoformat(), "customer_uuid": customer_uuid,
                    "category": category, "min_days": min_days},
        "columns": [
            _col("customer", "text", "Customer", "العميل"),
            _col("kind_label", "text", "Type", "النوع"),
            _col("number", "text", "Number", "الرقم"),
            _col("date", "date", "Date", "التاريخ"),
            _col("due_date", "date", "Due date", "تاريخ الاستحقاق"),
            _col("order_date", "date", "Order date", "تاريخ الطلب"),
            {**_col("order_items", "text", "Order items", "أصناف الطلب"), "wrap": True},
            {**_col("order_notes", "text", "Order notes", "ملاحظات الطلب"), "wrap": True},
            _col("days", "int", "Days outstanding", "أيام الاستحقاق"),
            _col("currency", "text", "Currency", "العملة"),
            _col("original", "money", "Amount", "المبلغ"),
            _col("settled", "money", "Settled", "المسدَّد"),
            _col("open", "money", "Open", "المتبقي"),
            _col("open_converted", "money", "Open (reporting currency)", "المتبقي (عملة التقرير)"),
        ],
        "rows": rows,
        "totals": totals,
        "unconverted": money.disclosure(),
    }


# --------------------------------------------------------------------------- #
# 4. Sales summary: sales, cost of sales and gross profit
# --------------------------------------------------------------------------- #

GROUP_BY = ("material", "category", "category_material")

CUSTOMER_CATEGORY_LABELS = {
    "roastery": {"en": "Roastery", "ar": "محمصة"},
    "restaurant": {"en": "Restaurant", "ar": "مطعم"},
    "minimarket": {"en": "Minimarket", "ar": "ميني ماركت"},
    "supermarket": {"en": "Supermarket", "ar": "سوبر ماركت"},
    "distributer": {"en": "Distributor", "ar": "موزّع"},
    "school": {"en": "School", "ar": "مدرسة"},
    "university": {"en": "University", "ar": "جامعة"},
    "hospital": {"en": "Hospital", "ar": "مشفى"},
}
_NO_CATEGORY = {"en": "No category", "ar": "بلا فئة"}


def category_label(value: Optional[str]) -> dict:
    if not value:
        return _NO_CATEGORY
    return CUSTOMER_CATEGORY_LABELS.get(value, {"en": value.replace("_", " ").capitalize(), "ar": value})


def line_costs(uow, coi_uuids: list[str], cost_ctx: dict) -> dict[str, dict]:
    """Cost of the stock each order line actually consumed, traced through its
    inventory events to the lots it drew from.

    The same rules as the material-profitability dashboard
    (dashboard/routes.py, `_material_profitability_result`), so the two agree:
    consumption is the NET of the line's sale and adjustment events (a quantity
    edit or a return posts a compensating adjustment, the sale itself is never
    rewritten), priced at the weighted cost of the lots the line DREW from.
    A lot whose cost is unknown is not priced at its neighbours' rate; that
    share of the line is reported as uncosted instead.

    Returns {line_uuid: {"cost": float, "uncosted_qty": float}}. A line with no
    stock movement (not fulfilled yet) is absent.
    """
    from app.domains.inventory.domain import InventoryDomain
    from models.common import InventoryEvent

    if not coi_uuids:
        return {}
    rows = (
        uow.session.query(
            InventoryEvent.customer_order_item_uuid,
            InventoryEvent.inventory_uuid,
            InventoryEvent.quantity,
        )
        .filter(
            InventoryEvent.account_uuid == uow.account_uuid,
            InventoryEvent.is_deleted.is_(False),
            InventoryEvent.event_type.in_(("sale", "adjustment")),
            # isnot(True), not is_(False): the column is nullable, and a NULL
            # row still moved stock (see the dashboard for the incident)
            InventoryEvent.affect_original.isnot(True),
            InventoryEvent.customer_order_item_uuid.in_(coi_uuids),
        )
        .all()
    )
    lines: dict[str, dict] = {}
    for coi_uuid, lot_uuid, qty in rows:
        rc = lines.setdefault(coi_uuid, {"signed": 0.0, "drew": defaultdict(float)})
        q = float(qty or 0)
        rc["signed"] += q
        if q < 0:
            rc["drew"][lot_uuid] += -q

    out = {}
    for coi_uuid, rc in lines.items():
        consumed = -rc["signed"]
        if consumed <= 1e-9:
            out[coi_uuid] = {"cost": 0.0, "uncosted_qty": 0.0}  # it all came back
            continue
        drew_known = drew_unknown = cost_known = 0.0
        for lot_uuid, drew in rc["drew"].items():
            lot_cost, _ = InventoryDomain._lot_cost_and_quantity(uow=uow, inventory_uuid=lot_uuid, ctx=cost_ctx)
            if lot_cost is None:
                drew_unknown += drew
            else:
                drew_known += drew
                cost_known += drew * lot_cost
        drew_total = drew_known + drew_unknown
        if drew_total <= 0:
            out[coi_uuid] = {"cost": 0.0, "uncosted_qty": consumed}
            continue
        costable = consumed * (drew_known / drew_total)
        out[coi_uuid] = {
            "cost": costable * (cost_known / drew_known) if drew_known else 0.0,
            "uncosted_qty": consumed - costable,
        }
    return out


def build_sales_summary(uow, *, date_from: date, date_to: date, target: Currency,
                        customer_uuid=None, category=None, material_type=None,
                        group_by: str = "material", cost_ctx: Optional[dict] = None) -> dict:
    """Invoiced sales over [date_from, date_to] by invoice date, with the cost
    of the stock those sales consumed and the gross profit between them.

    Sales are invoice lines at their price (credit and debit notes are not
    used by this business, so there is no gross/net split). Cost is traced
    from each line to the lots it drew from (`line_costs`), in the reporting
    currency at each lot's own receipt days. Gross profit and margin cover only
    the sales whose cost is known: a line not fulfilled yet (nothing has left
    stock) or drawn from a lot of unknown cost goes to "sales without cost"
    instead, so an undelivered order never reads as a 100% margin.

    group_by: "material" (default), "category" (customer category) or
    "category_material" (one row per category and material).
    """
    from app.domains.inventory.domain import InventoryDomain

    if group_by not in GROUP_BY:
        group_by = "material"
    s = uow.session
    acct = uow.account_uuid
    start = datetime.combine(date_from, time.min)
    end = datetime.combine(date_to + timedelta(days=1), time.min)
    money = _Money(uow, target)

    q = (
        s.query(
            InvoiceItem.uuid.label("line_uuid"),
            CustomerOrderItem.uuid.label("coi_uuid"),
            Invoice.uuid.label("invoice_uuid"),
            Invoice.customer_uuid,
            Invoice.created_at,
            Invoice.currency,
            InvoiceItem.price_per_unit,
            CustomerOrderItem.quantity,
            Material.uuid.label("material_uuid"),
            Material.name.label("material_name"),
            Material.sku,
            Material.type.label("material_type"),
            Material.measure_unit,
            InvoiceItem.unit,
            Customer.category.label("customer_category"),
        )
        .join(Invoice, Invoice.uuid == InvoiceItem.invoice_uuid)
        .join(CustomerOrderItem, CustomerOrderItem.uuid == InvoiceItem.customer_order_item_uuid)
        .join(Material, Material.uuid == CustomerOrderItem.material_uuid)
        .outerjoin(Customer, (Customer.uuid == Invoice.customer_uuid) & (Customer.account_uuid == acct))
        .filter(
            InvoiceItem.account_uuid == acct,
            Invoice.account_uuid == acct,
            CustomerOrderItem.account_uuid == acct,
            Material.account_uuid == acct,
            InvoiceItem.is_deleted.is_(False),
            invoice_is_live(),
            Invoice.created_at >= start,
            Invoice.created_at < end,
        )
    )
    if customer_uuid:
        q = q.filter(Invoice.customer_uuid == customer_uuid)
    if category:
        q = q.filter(Customer.category == category)
    if material_type:
        q = q.filter(Material.type == material_type)
    lines = q.all()

    # a caller running several reports in one request (the income statement)
    # passes one context so each lot is costed once, not once per call
    cost_ctx = cost_ctx or InventoryDomain.new_cost_context(currency=target)
    costs = line_costs(uow, [ln.coi_uuid for ln in lines], cost_ctx)

    def key_of(ln):
        if group_by == "category":
            return (ln.customer_category or "",)
        if group_by == "category_material":
            return (ln.customer_category or "", ln.material_uuid)
        return (ln.material_uuid,)

    groups: dict[tuple, dict] = {}
    invoices_per: dict[tuple, set] = defaultdict(set)
    customers_per: dict[tuple, set] = defaultdict(set)
    all_invoices: set = set()
    all_customers: set = set()
    for ln in lines:
        sales = money(float(ln.price_per_unit) * float(ln.quantity or 0), ln.currency, ln.created_at)
        if sales is None:
            continue
        k = key_of(ln)
        row = groups.get(k)
        if row is None:
            row = groups[k] = {"quantity": 0.0, "sales": 0.0, "cost": 0.0, "uncosted_sales": 0.0}
            if group_by != "category":
                row.update({
                    "material_uuid": ln.material_uuid,
                    "material": ln.material_name,
                    "sku": ln.sku,
                    "material_type": ln.material_type,
                    "unit": ln.measure_unit or ln.unit,
                })
            if group_by != "material":
                row["category"] = category_label(ln.customer_category)
                row["category_key"] = ln.customer_category or ""
        qty = float(ln.quantity or 0)
        row["quantity"] += qty
        row["sales"] += sales
        lc = costs.get(ln.coi_uuid)
        if lc is None:
            row["uncosted_sales"] += sales  # not fulfilled: nothing has left stock yet
        else:
            row["cost"] += lc["cost"]
            if lc["uncosted_qty"] > 1e-9 and qty:
                # the share of the line drawn from lots of unknown cost
                row["uncosted_sales"] += sales * min(1.0, lc["uncosted_qty"] / qty)
        invoices_per[k].add(ln.invoice_uuid)
        customers_per[k].add(ln.customer_uuid)
        all_invoices.add(ln.invoice_uuid)
        all_customers.add(ln.customer_uuid)

    rows = []
    total_sales = sum(r["sales"] for r in groups.values())
    for k, r in groups.items():
        r["invoices"] = len(invoices_per[k])
        r["customers"] = len(customers_per[k])
        costed_sales = r["sales"] - r["uncosted_sales"]
        if costed_sales > MONEY_TOLERANCE:
            r["gross_profit"] = costed_sales - r["cost"]
            r["margin"] = round(r["gross_profit"] / costed_sales * 100, 1)
        else:
            r["gross_profit"] = None  # nothing delivered and costed yet
            r["margin"] = None
        r["avg_price"] = _r(r["sales"] / r["quantity"]) if r["quantity"] and group_by != "category" else None
        r["share"] = round(r["sales"] / total_sales * 100, 1) if abs(total_sales) > MONEY_TOLERANCE else 0.0
        for f in ("sales", "cost", "uncosted_sales"):
            r[f] = _r(r[f])
        if r["gross_profit"] is not None:
            r["gross_profit"] = _r(r["gross_profit"])
        r["quantity"] = round(r["quantity"], 3)
        rows.append(r)
    if group_by == "material":
        rows.sort(key=lambda r: -r["sales"])
    else:
        # categories by their total sales, then materials by sales inside each
        cat_sales = defaultdict(float)
        for r in rows:
            cat_sales[r["category_key"]] += r["sales"]
        rows.sort(key=lambda r: (-cat_sales[r["category_key"]], r["category_key"], -r["sales"]))

    totals = {f: _r(sum(r[f] for r in rows)) for f in ("sales", "cost", "uncosted_sales")}
    costed_total = totals["sales"] - totals["uncosted_sales"]
    if costed_total > MONEY_TOLERANCE:
        totals["gross_profit"] = _r(costed_total - totals["cost"])
        totals["margin"] = round(totals["gross_profit"] / costed_total * 100, 1)
    totals["invoices"] = len(all_invoices)
    totals["customers"] = len(all_customers)
    totals["share"] = 100.0 if rows else 0.0

    cols = []
    if group_by != "material":
        cols.append(_col("category", "text", "Customer category", "فئة العميل"))
    if group_by != "category":
        cols += [
            _col("material", "text", "Material", "المادة"),
            _col("sku", "text", "SKU", "رمز المادة"),
            _col("unit", "text", "Unit", "الوحدة"),
            _col("quantity", "number", "Quantity", "الكمية"),
        ]
    cols += [
        _col("invoices", "int", "Invoices", "الفواتير"),
        _col("customers", "int", "Customers", "العملاء"),
        _col("sales", "money", "Sales", "المبيعات"),
        _col("cost", "money", "Cost of sales", "تكلفة المبيعات"),
        _col("gross_profit", "money", "Gross profit", "إجمالي الربح"),
        _col("margin", "pct", "Gross margin", "هامش الربح"),
        _col("uncosted_sales", "money", "Sales without cost", "مبيعات بلا تكلفة"),
    ]
    if group_by != "category":
        cols.append(_col("avg_price", "money", "Avg. price", "متوسط السعر"))
    cols.append(_col("share", "pct", "% of sales", "٪ من المبيعات"))

    return {
        "report": "sales-summary",
        "target_currency": target.value,
        "filters": {"from": date_from.isoformat(), "to": date_to.isoformat(),
                    "customer_uuid": customer_uuid, "category": category,
                    "material_type": material_type, "group_by": group_by},
        "columns": cols,
        "rows": rows,
        "totals": totals,
        "unconverted": money.disclosure(),
    }


# --------------------------------------------------------------------------- #
# Filter options
# --------------------------------------------------------------------------- #

def filter_options(uow) -> dict:
    s = uow.session
    acct = uow.account_uuid
    custs = (
        s.query(Customer.uuid, Customer.company_name, Customer.full_name, Customer.category)
        .filter(Customer.account_uuid == acct, Customer.is_deleted.is_(False))
        .all()
    )
    customers = sorted(
        ({"uuid": c.uuid, "name": customer_display_name(c), "category": c.category or ""} for c in custs),
        key=lambda c: c["name"].lower(),
    )
    types = (
        s.query(Material.type)
        .filter(Material.account_uuid == acct, Material.is_deleted.is_(False))
        .distinct()
        .all()
    )
    return {
        "customers": customers,
        "categories": sorted({c["category"] for c in customers if c["category"]}),
        "material_types": sorted({t for (t,) in types if t}),
        "currencies": [c.value for c in Currency],
        "aging_buckets": [k for k, _, _ in AGING_BUCKETS],
    }
