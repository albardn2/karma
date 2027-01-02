"""Monthly income statement: this month, % of net sales, last month, year to date.

KARMA has no general ledger, so every line is rebuilt from operational records
in the reporting currency, each amount at its own day's rate (the Sales Summary
and profitability dashboards' rule). The business asked for a simple,
purchase-based statement (2026-12-26):

  Gross sales ....... invoice lines at their price (the Sales Summary's figure,
                      so the two always agree) plus customer debit notes;
                      broken down by product and by customer category
  Net sales ......... gross sales: discounts, returns and free goods are not
                      used today
  Cost of sales ..... the cost of what was SOLD in the period (perpetual
                      method): each invoice line traced to the lots it drew
                      from, at their cost (the Sales Summary's cost, so the two
                      agree). Buying stock is not a cost: it sits in inventory
                      until it is sold (the matching principle). A purchase-
                      based version was tried first and dropped (2026-12-26):
                      a month that stocked up looked like a loss and the next
                      one too good.
  Reconciliation .... under the statement, the periodic view of the same cost:
                      opening inventory + purchases received + stock added by
                      hand - closing inventory. The difference to the traced cost is stock
                      that left without a sale (waste, count losses), sales
                      with no known cost yet, or stock added by hand. Machinery
                      and vehicles bought on a PO are fixed assets, not stock,
                      and are left out of purchases.
  Stock losses ...... what counts and write-offs found missing (negative) or
    and gains         extra (positive), at the lots' cost, part of cost of sales.
                      Quantities corrected by hand before counts existed
                      are not here; they stay in the reconciliation difference.
  Operating expenses  one line per expense category, salaries included
                      when booked as an expense. The lines follow ExpenseCategory,
                      so a category added there appears here on its own. An
                      expense whose stored category is no longer in the enum is
                      counted under "other" rather than dropped.
  Operating profit .. the bottom line: no interest, exchange differences, other
                      income or tax are recorded today.

Signs: revenue is positive, every cost negative, so a subtotal is a plain sum
and "% of net sales" reads naturally (a cost is a negative share).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy import and_, func

from app.domains.inventory.domain import InventoryDomain
from app.domains.reporting.balance_sheet import _inventory
from app.domains.reporting.receivables import invoice_is_live
from app.domains.reporting.reports import _Money, _col, _r, build_sales_summary
from app.dto.common_enums import Currency
from app.dto.expense import ExpenseCategory
from app.dto.material import MaterialType
from models.common import (
    MONEY_TOLERANCE,
    CreditNoteItem,
    DebitNoteItem,
    Expense,
    InvoiceItem,
    Material,
    PurchaseOrder,
    PurchaseOrderItem,
)

REPORT_ID = "income-statement"
PERIODS = ("this", "last", "ytd")

# bought on a PO but capital, not cost of sales
FIXED_ASSET_TYPES = (MaterialType.MACHINERY_AND_EQUIPMENT.value, MaterialType.VEHICLE.value)
STOCK_DIFF_EVENTS = ("stock_count", "write_off")
OTHER_CATEGORY = ExpenseCategory.OTHER.value

L = {
    "revenue": {"en": "Revenue", "ar": "الإيرادات"},
    "gross_sales": {"en": "Gross sales", "ar": "إجمالي المبيعات"},
    "net_sales": {"en": "Net sales", "ar": "صافي المبيعات"},
    "cost_of_sales": {"en": "Cost of sales", "ar": "تكلفة المبيعات"},
    "cogs": {"en": "Cost of goods sold", "ar": "تكلفة البضاعة المباعة"},
    "stock_diff": {"en": "Stock losses and gains", "ar": "خسائر ومكاسب المخزون"},
    "recon_diff": {"en": "Stock losses and gains (above)", "ar": "خسائر ومكاسب المخزون (أعلاه)"},
    "recon": {"en": "Cost of sales reconciliation", "ar": "مطابقة تكلفة المبيعات"},
    "opening": {"en": "Opening inventory", "ar": "مخزون أول المدة"},
    "purchases": {"en": "Plus: purchases received", "ar": "يُضاف: المشتريات المستلمة"},
    "manual_in": {"en": "Plus: stock added by hand", "ar": "يُضاف: مخزون مُدخل يدويًا"},
    "closing": {"en": "Less: closing inventory", "ar": "يُطرح: مخزون آخر المدة"},
    "implied": {"en": "Inventory used", "ar": "المخزون المستهلك"},
    "traced": {"en": "Cost of goods sold (above)", "ar": "تكلفة البضاعة المباعة (أعلاه)"},
    "difference": {"en": "Difference", "ar": "الفرق"},
    "gross_profit": {"en": "Gross profit", "ar": "مجمل الربح"},
    "opex": {"en": "Operating expenses", "ar": "المصاريف التشغيلية"},
    "total_opex": {"en": "Total operating expenses", "ar": "إجمالي المصاريف التشغيلية"},
    "operating_profit": {"en": "Operating profit", "ar": "الربح التشغيلي"},
    "by_product": {"en": "By product", "ar": "حسب المنتج"},
    "by_category": {"en": "By customer category", "ar": "حسب فئة العميل"},
    "debit_notes": {"en": "Debit notes", "ar": "إشعارات مدينة"},
}

# Names for the expense lines. A category added to ExpenseCategory without an
# entry here still gets its line, titled from its value.
CATEGORY_LABELS = {
    "electricity": {"en": "Electricity", "ar": "كهرباء"},
    "water": {"en": "Water", "ar": "مياه"},
    "rent": {"en": "Rent", "ar": "إيجار"},
    "maintenance": {"en": "Maintenance", "ar": "صيانة"},
    "equipment": {"en": "Equipment", "ar": "معدات"},
    "supplies": {"en": "Supplies", "ar": "مستلزمات"},
    "travel": {"en": "Travel", "ar": "سفر وتنقل"},
    "meals": {"en": "Meals", "ar": "وجبات"},
    "other": {"en": "Other", "ar": "أخرى"},
    "employee_salaries": {"en": "Employee salaries", "ar": "رواتب الموظفين"},
    "fuel": {"en": "Fuel", "ar": "وقود"},
}


REASON_LABELS = {
    "damaged": {"en": "Damaged", "ar": "تالف"},
    "expired": {"en": "Expired", "ar": "منتهي الصلاحية"},
    "sample_or_gift": {"en": "Sample or gift", "ar": "عينة أو هدية"},
    "failed_batch": {"en": "Failed batch", "ar": "دفعة فاشلة"},
    "theft_or_missing": {"en": "Theft or missing", "ar": "سرقة أو نقص"},
    "entry_mistake": {"en": "Entry mistake", "ar": "خطأ في الإدخال"},
    "unknown": {"en": "Unknown reason", "ar": "سبب غير معروف"},
}


def expense_categories() -> list[str]:
    """The operating-expense lines, in the order the enum lists them."""
    return [c.value for c in ExpenseCategory]


def expense_line(category: Optional[str]) -> str:
    """The category an expense is reported under: its own, or "other" when the
    stored value is not (or no longer) a category."""
    c = (category or "").strip().lower()
    return c if c in {x.value for x in ExpenseCategory} else OTHER_CATEGORY


def category_label(category: str) -> dict:
    if category in CATEGORY_LABELS:
        return CATEGORY_LABELS[category]
    text = category.replace("_", " ").capitalize()
    return {"en": text, "ar": text}


def month_periods(month: date, today: date) -> dict[str, tuple[date, date]]:
    """Inclusive [from, to] for this month (to today when it is the current
    month), the whole previous month, and 1 January to this month's end."""
    start = month.replace(day=1)
    next_start = (start + timedelta(days=32)).replace(day=1)
    end = min(next_start - timedelta(days=1), today)
    last_end = start - timedelta(days=1)
    return {
        "this": (start, end),
        "last": (last_end.replace(day=1), last_end),
        "ytd": (start.replace(month=1), end),
    }


def pct_of(value: Optional[float], base: Optional[float]) -> Optional[float]:
    if value is None or base is None or abs(base) <= MONEY_TOLERANCE:
        return None
    return round(value / base * 100, 1)


class _Buckets:
    """Amounts per statement line (and per child of a line), per period."""

    def __init__(self, periods: dict[str, tuple[date, date]]):
        self.periods = periods
        self.lines: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        # line -> child key -> {"label", "group", "values"}
        self.children: dict[str, dict[str, dict]] = defaultdict(dict)

    def periods_of(self, when) -> list[str]:
        d = when.date() if isinstance(when, datetime) else when
        return [p for p, (a, b) in self.periods.items() if a <= d <= b]

    def child(self, line: str, key: str, label: dict, group: Optional[str], period: str, amount: float):
        c = self.children[line].setdefault(key, {"label": label, "group": group, "values": defaultdict(float)})
        c["values"][period] += amount

    def add(self, line: str, period: str, amount: float, child: Optional[tuple] = None):
        self.lines[line][period] += amount
        if child:
            self.child(line, child[0], child[1], child[2], period, amount)

    def add_dated(self, line: str, when, amount: float, child: Optional[tuple] = None):
        for p in self.periods_of(when):
            self.add(line, p, amount, child)


def _sales(uow, b: _Buckets, target: Currency, unconverted: list, cost_ctx: dict) -> dict[str, float]:
    """Gross sales by product and by customer category, and the traced cost of
    what was sold, from the Sales Summary. Returns the sales with no known cost
    (not delivered yet, or drawn from a lot of unknown cost), per period."""
    uncosted = {}
    for p, (a, z) in b.periods.items():
        s = build_sales_summary(uow, date_from=a, date_to=z, target=target, group_by="category_material",
                                cost_ctx=cost_ctx)
        unconverted.append(s["unconverted"])
        uncosted[p] = s["totals"].get("uncosted_sales", 0.0)
        for r in s["rows"]:
            product = ("m:" + r["material_uuid"], {"en": r["material"], "ar": r["material"]}, None)
            b.add("gross_sales", p, r["sales"], (*product[:2], "by_product"))
            b.child("gross_sales", "c:" + r["category_key"], r["category"], "by_category", p, r["sales"])
            b.add("cogs", p, -r["cost"], product)
    return uncosted


def _debit_notes(uow, b: _Buckets, money: _Money, start: datetime, cutoff: datetime) -> None:
    """Customer debit notes add to sales. Supplier-side notes (vendor or PO
    line set) are purchasing, not sales. A note on an invoice line goes with
    its invoice: deleting an order does not delete the notes on it."""
    rows = (
        uow.session.query(DebitNoteItem.amount, DebitNoteItem.currency, DebitNoteItem.created_at)
        .filter(
            DebitNoteItem.account_uuid == uow.account_uuid,
            DebitNoteItem.is_deleted.is_(False),
            DebitNoteItem.created_at >= start,
            DebitNoteItem.created_at < cutoff,
            DebitNoteItem.vendor_uuid.is_(None),
            DebitNoteItem.purchase_order_item_uuid.is_(None),
            (DebitNoteItem.invoice_item_uuid.isnot(None)) | (DebitNoteItem.customer_uuid.isnot(None)),
            (DebitNoteItem.invoice_item_uuid.is_(None)) | DebitNoteItem.invoice_item.has(
                and_(InvoiceItem.is_deleted.is_(False), InvoiceItem.invoice.has(invoice_is_live()))
            ),
        )
        .all()
    )
    for amount, ccy, at in rows:
        v = money(float(amount or 0), ccy, at)
        if v is None:
            continue
        b.add_dated("gross_sales", at, v, ("debit_notes", L["debit_notes"], "by_product"))
        # under the category breakdown too, so both add up to the line
        for p in b.periods_of(at):
            b.child("gross_sales", "c:debit_notes", L["debit_notes"], "by_category", p, v)


def _purchases(uow, b: _Buckets, money: _Money, start: datetime, cutoff: datetime) -> None:
    """For the reconciliation: what was received on purchase orders, on the
    day it was received, adjusted by the supplier debit and credit notes on the
    line. Lot costing prices a receipt at that adjusted price whenever the note
    was raised, so the notes count here on the receipt day too, or the
    reconciliation would not tie to the inventory value."""
    acct = uow.account_uuid
    s = uow.session

    def note_sum(model):
        return (
            s.query(model.purchase_order_item_uuid.label("poi"), func.sum(model.amount).label("amt"))
            .filter(model.account_uuid == acct, model.is_deleted.is_(False),
                    model.purchase_order_item_uuid.isnot(None))
            .group_by(model.purchase_order_item_uuid)
            .subquery()
        )

    debit, credit = note_sum(DebitNoteItem), note_sum(CreditNoteItem)
    rows = (
        s.query(
            PurchaseOrderItem.price_per_unit, PurchaseOrderItem.quantity_received, PurchaseOrderItem.currency,
            PurchaseOrderItem.fulfilled_at, Material.uuid, Material.name,
            func.coalesce(debit.c.amt, 0), func.coalesce(credit.c.amt, 0),
        )
        .outerjoin(debit, debit.c.poi == PurchaseOrderItem.uuid)
        .outerjoin(credit, credit.c.poi == PurchaseOrderItem.uuid)
        .join(PurchaseOrder, PurchaseOrder.uuid == PurchaseOrderItem.purchase_order_uuid)
        .join(Material, Material.uuid == PurchaseOrderItem.material_uuid)
        .filter(
            PurchaseOrderItem.account_uuid == acct,
            PurchaseOrder.account_uuid == acct,
            Material.account_uuid == acct,
            PurchaseOrderItem.is_deleted.is_(False),
            PurchaseOrder.is_deleted.is_(False),
            PurchaseOrderItem.is_fulfilled.is_(True),
            PurchaseOrderItem.fulfilled_at >= start,
            PurchaseOrderItem.fulfilled_at < cutoff,
            Material.type.notin_(FIXED_ASSET_TYPES),
        )
        .all()
    )
    for price, qty, ccy, at, mu, name, dn, cn in rows:
        v = money(float(price or 0) * float(qty or 0) + float(dn) - float(cn), ccy, at)
        if v is not None:
            b.add_dated("purchases", at, v, ("m:" + mu, {"en": name, "ar": name}, None))


def _manual_stock(uow, b: _Buckets, cost_ctx: dict, start: datetime, cutoff: datetime) -> None:
    """For the reconciliation: stock added by hand (an opening balance, a count
    gain), valued at its lot's cost. Without it, a business that loads stock
    by hand rather than on a PO never reconciles. A lot of unknown cost adds
    nothing here, as it adds nothing to the inventory value either."""
    from models.common import InventoryEvent

    acct = uow.account_uuid
    rows = (
        uow.session.query(InventoryEvent.inventory_uuid, InventoryEvent.quantity, InventoryEvent.created_at,
                          Material.uuid, Material.name)
        .join(Material, Material.uuid == InventoryEvent.material_uuid)
        .filter(
            InventoryEvent.account_uuid == acct,
            Material.account_uuid == acct,
            InventoryEvent.is_deleted.is_(False),
            InventoryEvent.event_type.in_(("manual", "adjustment")),
            InventoryEvent.quantity > 0,
            InventoryEvent.customer_order_item_uuid.is_(None),
            InventoryEvent.purchase_order_item_uuid.is_(None),
            InventoryEvent.process_uuid.is_(None),
            InventoryEvent.debit_note_item_uuid.is_(None),
            InventoryEvent.credit_note_item_uuid.is_(None),
            Material.type.notin_(FIXED_ASSET_TYPES),
            InventoryEvent.created_at >= start,
            InventoryEvent.created_at < cutoff,
        )
        .all()
    )
    for lot, qty, at, mu, name in rows:
        cost, _ = InventoryDomain._lot_cost_and_quantity(uow=uow, inventory_uuid=lot, ctx=cost_ctx)
        if cost is not None:
            b.add_dated("manual_in", at, float(qty) * cost, ("m:" + mu, {"en": name, "ar": name}, None))


def _stock_differences(uow, b: _Buckets, cost_ctx: dict, start: datetime, cutoff: datetime) -> None:
    """Counts and write-offs, on the day the shelf was counted, at each lot's
    cost: a loss is a cost (negative), stock found reduces it."""
    from models.common import InventoryEvent

    acct = uow.account_uuid
    rows = (
        uow.session.query(InventoryEvent.inventory_uuid, InventoryEvent.quantity, InventoryEvent.created_at,
                          InventoryEvent.reason, Material.uuid, Material.name)
        .join(Material, Material.uuid == InventoryEvent.material_uuid)
        .filter(
            InventoryEvent.account_uuid == acct,
            Material.account_uuid == acct,
            InventoryEvent.is_deleted.is_(False),
            InventoryEvent.event_type.in_(STOCK_DIFF_EVENTS),
            Material.type.notin_(FIXED_ASSET_TYPES),
            InventoryEvent.created_at >= start,
            InventoryEvent.created_at < cutoff,
        )
        .all()
    )
    for lot, qty, at, reason, mu, name in rows:
        cost, _ = InventoryDomain._lot_cost_and_quantity(uow=uow, inventory_uuid=lot, ctx=cost_ctx)
        if cost is None:
            continue
        why = REASON_LABELS.get(reason, REASON_LABELS["unknown"])
        label = {k: f"{name}: {v}" for k, v in why.items()}
        b.add_dated("stock_diff", at, float(qty) * cost, (f"m:{mu}:{reason}", label, None))


def _expenses(uow, b: _Buckets, money: _Money, start: datetime, cutoff: datetime) -> None:
    for amount, ccy, at, category in (
        uow.session.query(Expense.amount, Expense.currency, Expense.created_at, Expense.category)
        .filter(Expense.account_uuid == uow.account_uuid, Expense.is_deleted.is_(False),
                Expense.created_at >= start, Expense.created_at < cutoff)
        .all()
    ):
        v = money(float(amount or 0), ccy, at)
        if v is not None:
            b.add_dated("x:" + expense_line(category), at, -v)


def layout() -> list[tuple]:
    """The statement, top to bottom: ("header", key) | ("line", key, label) |
    ("subtotal", key, [line keys summed]). Expense lines come from the enum."""
    opex = [("line", "x:" + c, category_label(c)) for c in expense_categories()]
    return [
        ("header", "revenue"),
        ("line", "gross_sales", L["gross_sales"]),
        ("subtotal", "net_sales", ["gross_sales"]),
        ("header", "cost_of_sales"),
        ("line", "cogs", L["cogs"]),
        ("line", "stock_diff", L["stock_diff"]),
        ("subtotal", "gross_profit", ["net_sales", "cogs", "stock_diff"]),
        ("header", "opex"),
        *opex,
        ("subtotal", "total_opex", [k for _, k, _ in opex]),
        ("subtotal", "operating_profit", ["gross_profit", "total_opex"]),
    ]


# the subtotals that read as results, drawn heavier than a section total
MAJOR = ("net_sales", "gross_profit", "operating_profit")


def assemble(b: _Buckets) -> list[dict]:
    """Turn the buckets into the statement's lines, subtotals included."""
    values: dict[str, dict[str, float]] = {}
    out = []
    for kind, key, extra in [(e[0], e[1], e[2] if len(e) > 2 else None) for e in layout()]:
        if kind == "header":
            out.append({"key": key, "kind": "header", "label": L[key]})
            continue
        if kind == "line":
            vals = {p: _r(b.lines[key][p]) for p in PERIODS}
            label = extra
        else:
            vals = {p: _r(sum(values[k][p] for k in extra)) for p in PERIODS}
            label = L[key]
        values[key] = vals
        item = {"key": key, "kind": kind if kind == "line" else ("result" if key in MAJOR else "subtotal"),
                "label": label, "values": vals, "children": []}
        if kind == "line":
            kids = [
                {"label": c["label"], "group": L[c["group"]] if c["group"] else None,
                 "group_key": c["group"], "values": {p: _r(c["values"][p]) for p in PERIODS}}
                for c in b.children[key].values()
                if any(abs(c["values"][p]) > MONEY_TOLERANCE for p in PERIODS)
            ]
            order = {"by_product": 0, "by_category": 1, None: 0}
            kids.sort(key=lambda c: (order[c["group_key"]], -abs(c["values"]["ytd"])))
            item["children"] = kids
        out.append(item)
    net = values["net_sales"]["this"]
    for item in out:
        if item["kind"] != "header":
            item["pct"] = pct_of(item["values"]["this"], net)
            for c in item["children"]:
                c["pct"] = pct_of(c["values"]["this"], net)
    return out


def reconciliation(b: _Buckets, stock: dict[date, float]) -> list[dict]:
    """Opening + purchases - closing = inventory used, against the traced cost
    of goods sold. `stock` is the inventory value at the end of each day it
    names. Memo lines: positive amounts, no share of net sales."""
    def per(fn):
        return {p: _r(fn(a, z)) for p, (a, z) in b.periods.items()}

    opening = per(lambda a, z: stock[a - timedelta(days=1)])
    closing = per(lambda a, z: -stock[z])
    purchases = {p: _r(b.lines["purchases"][p]) for p in PERIODS}
    manual_in = {p: _r(b.lines["manual_in"][p]) for p in PERIODS}
    implied = {p: _r(opening[p] + purchases[p] + manual_in[p] + closing[p]) for p in PERIODS}
    traced = {p: _r(-b.lines["cogs"][p]) for p in PERIODS}
    lost = {p: _r(-b.lines["stock_diff"][p]) for p in PERIODS}
    diff = {p: _r(implied[p] - traced[p] - lost[p]) for p in PERIODS}
    def kids(line):
        out = [
            {"label": c["label"], "group": None, "group_key": None, "pct": None,
             "values": {p: _r(c["values"][p]) for p in PERIODS}}
            for c in b.children[line].values()
            if any(abs(c["values"][p]) > MONEY_TOLERANCE for p in PERIODS)
        ]
        return sorted(out, key=lambda c: -abs(c["values"]["ytd"]))

    def ln(key, kind, vals, children=()):
        return {"key": key, "kind": kind, "label": L[key], "values": vals, "pct": None,
                "children": list(children), "memo": True}

    return [
        {"key": "recon", "kind": "header", "label": L["recon"], "memo": True},
        ln("opening", "line", opening),
        ln("purchases", "line", purchases, kids("purchases")),
        ln("manual_in", "line", manual_in, kids("manual_in")),
        ln("closing", "line", closing),
        ln("implied", "subtotal", implied),
        ln("traced", "line", traced),
        ln("recon_diff", "line", lost),
        ln("difference", "subtotal", diff),
    ]


def operating_profit_between(uow, *, date_from: date, date_to: date, target: Currency) -> tuple[float, dict]:
    """Operating profit over one range by the statement's rules, without the
    reconciliation: the balance sheet's current-year profit."""
    b = _Buckets({"ytd": (date_from, date_to)})
    money = _Money(uow, target)
    start = datetime.combine(date_from, time.min)
    cutoff = datetime.combine(date_to + timedelta(days=1), time.min)
    cost_ctx = InventoryDomain.new_cost_context(currency=target)
    uncosted = _sales(uow, b, target, [], cost_ctx)
    _stock_differences(uow, b, cost_ctx, start, cutoff)
    _debit_notes(uow, b, money, start, cutoff)
    _expenses(uow, b, money, start, cutoff)
    sales = b.lines["gross_sales"]["ytd"]
    cost = -b.lines["cogs"]["ytd"] - b.lines["stock_diff"]["ytd"]
    expenses = -sum(v["ytd"] for k, v in b.lines.items() if k.startswith("x:"))
    return sales - cost - expenses, {
        "from": date_from.isoformat(),
        "sales": _r(sales), "cost_of_sales": _r(cost), "expenses": _r(expenses),
        "uncosted_sales": _r(uncosted["ytd"]),
    }


def build_income_statement(uow, *, month: date, target: Currency, today: Optional[date] = None) -> dict:
    today = today or datetime.utcnow().date()
    periods = month_periods(month, today)
    first = min(a for a, _ in periods.values())
    last = max(z for _, z in periods.values())
    start = datetime.combine(first, time.min)
    cutoff = datetime.combine(last + timedelta(days=1), time.min)

    b = _Buckets(periods)
    money = _Money(uow, target)
    # one lot-cost cache for the whole request: the three sales periods, the
    # manual stock and the four inventory valuations all cost the same lots
    cost_ctx = InventoryDomain.new_cost_context(currency=target)
    unconverted = []
    uncosted_sales = _sales(uow, b, target, unconverted, cost_ctx)
    _debit_notes(uow, b, money, start, cutoff)
    _purchases(uow, b, money, start, cutoff)
    _manual_stock(uow, b, cost_ctx, start, cutoff)
    _stock_differences(uow, b, cost_ctx, start, cutoff)
    _expenses(uow, b, money, start, cutoff)
    lines = assemble(b)

    # inventory value at the end of each day the reconciliation needs
    days = {d for a, z in periods.values() for d in (a - timedelta(days=1), z)}
    stock: dict[date, float] = {}
    stock_note = {"uncosted_lots": 0, "negative_lots": 0}
    for d in days:
        by_type, note = _inventory(uow, d, target, cost_ctx)
        stock[d] = sum(r["amount"] for rows_ in by_type.values() for r in rows_)
        for k in stock_note:
            stock_note[k] = max(stock_note[k], note[k])
    lines += reconciliation(b, stock)

    # the same statement flattened for the Excel export
    rows = []
    for ln in lines:
        if ln["kind"] == "header":
            rows.append({"line": ln["label"]})
            continue
        pad = "    " if ln["kind"] == "line" else ""
        rows.append({"line": {k: pad + v for k, v in ln["label"].items()},
                     "this": ln["values"]["this"], "pct": ln["pct"],
                     "last": ln["values"]["last"], "ytd": ln["values"]["ytd"]})
        group = None
        for c in ln["children"]:
            if c["group"] and c["group_key"] != group:
                group = c["group_key"]
                rows.append({"line": {k: "        " + v for k, v in c["group"].items()}})
            rows.append({"line": {k: "          " + v for k, v in c["label"].items()},
                         "this": c["values"]["this"], "pct": c["pct"],
                         "last": c["values"]["last"], "ytd": c["values"]["ytd"]})

    disclosure = money.disclosure()
    for part in unconverted:
        disclosure["count"] += part.get("count", 0)
        for k, v in part.get("by_currency", {}).items():
            disclosure["by_currency"][k] = _r(disclosure["by_currency"].get(k, 0) + v)

    iso = {p: {"from": a.isoformat(), "to": z.isoformat()} for p, (a, z) in periods.items()}
    return {
        "report": REPORT_ID,
        "target_currency": target.value,
        "filters": {"month": month.strftime("%Y-%m"), "from": iso["this"]["from"], "to": iso["this"]["to"]},
        "periods": iso,
        "lines": lines,
        "uncosted_sales": {p: _r(v) for p, v in uncosted_sales.items()},
        "stock": {**stock_note, "estimated_lots": len(InventoryDomain.estimated_lots(uow, cost_ctx))},
        "columns": [
            _col("line", "text", "Line", "البند"),
            _col("this", "money", f"This month ({iso['this']['from']} – {iso['this']['to']})",
                 f"هذا الشهر ({iso['this']['from']} – {iso['this']['to']})"),
            _col("pct", "pct", "% of net sales", "٪ من صافي المبيعات"),
            _col("last", "money", f"Last month ({iso['last']['from'][:7]})", f"الشهر الماضي ({iso['last']['from'][:7]})"),
            _col("ytd", "money", f"Year to date ({iso['ytd']['from']} – {iso['ytd']['to']})",
                 f"منذ بداية السنة ({iso['ytd']['from']} – {iso['ytd']['to']})"),
        ],
        "rows": rows,
        "totals": {},
        "unconverted": disclosure,
    }
