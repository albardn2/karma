"""Balance sheet as of a day.

KARMA has no general ledger, so every line is rebuilt from the operational
records, in the reporting currency:

Assets
  Cash and bank ............ typed in by the user (not derived; see below)
  Receivables .............. the Customer Balance Summary's open balance, at the
                             as-of day's rate
  Raw materials & packaging  stock on hand of raw_material lots x lot cost
  WIP & finished goods ..... the same for prepared (semi-finished) and product
  Equipment & vehicles ..... fixed assets at cost less straight-line
                             depreciation, never below zero
  Advances to suppliers .... paid more than has been received on a PO
Liabilities
  Supplier payables ........ value received on purchase orders less payouts
  Unpaid expenses .......... expenses less the payouts made against them
  External debt ............ typed in by the user
Equity (derived: assets - liabilities, so the sheet always balances)
  Current-year profit ...... the income statement's operating profit from
                             1 January of the as-of year (one rule for both)
  Capital & retained earnings  the balancing remainder

Cash and debt are entered rather than read from Financial Accounts because the
account flags do not say which account is what (two bank accounts here are
marked "external" only because one internal account is allowed per currency).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import Optional

from sqlalchemy import func

from app.domains.inventory.domain import InventoryDomain
from app.domains.reporting.receivables import cutoff_for
from app.domains.reporting.reports import _Money, _col, _r, build_customer_balances
from app.dto.common_enums import Currency
from app.dto.material import MaterialType
from models.common import (
    MONEY_TOLERANCE,
    CreditNoteItem,
    DebitNoteItem,
    Expense,
    FixedAsset,
    Inventory,
    InventoryEvent,
    Material,
    Payout,
    PurchaseOrder,
    PurchaseOrderItem,
    Vendor,
)

REPORT_ID = "balance-sheet"

L = {
    "assets": {"en": "Assets", "ar": "الأصول"},
    "cash": {"en": "Cash and bank", "ar": "النقد والبنوك"},
    "receivables": {"en": "Receivables", "ar": "الذمم المدينة"},
    "raw": {"en": "Raw materials and packaging", "ar": "المواد الخام والتغليف"},
    "finished": {"en": "Work in progress and finished goods", "ar": "إنتاج قيد التشغيل وبضاعة تامة"},
    "fixed": {"en": "Equipment and vehicles (net of depreciation)", "ar": "المعدات والمركبات (بعد الإهلاك)"},
    "advances": {"en": "Advances to suppliers", "ar": "دفعات مقدمة للموردين"},
    "total_assets": {"en": "Total assets", "ar": "إجمالي الأصول"},
    "liabilities": {"en": "Liabilities", "ar": "الالتزامات"},
    "payables": {"en": "Supplier payables", "ar": "ذمم الموردين الدائنة"},
    "unpaid_expenses": {"en": "Unpaid expenses", "ar": "مصروفات غير مدفوعة"},
    "debt": {"en": "External debt", "ar": "الديون الخارجية"},
    "total_liabilities": {"en": "Total liabilities", "ar": "إجمالي الالتزامات"},
    "equity": {"en": "Equity", "ar": "حقوق الملكية"},
    "profit": {"en": "Current-year profit", "ar": "ربح السنة الحالية"},
    "capital": {"en": "Capital and retained earnings (balancing)", "ar": "رأس المال والأرباح المحتجزة (رصيد موازن)"},
    "total_equity": {"en": "Total equity", "ar": "إجمالي حقوق الملكية"},
    "total_le": {"en": "Total liabilities and equity", "ar": "إجمالي الالتزامات وحقوق الملكية"},
}
TYPE_LABELS = {
    "raw_material": {"en": "Raw material", "ar": "مادة خام"},
    "prepared": {"en": "Work in progress", "ar": "قيد التشغيل"},
    "product": {"en": "Finished good", "ar": "بضاعة تامة"},
}
# a fixed asset's price carries no currency of its own; the Fixed Assets
# screen shows it in dollars, so dollars it is unless its PO line says otherwise
FIXED_ASSET_DEFAULT_CURRENCY = Currency.USD


def net_book_value(cost: float, annual_rate_pct: float, purchase_date: datetime, as_of: date) -> float:
    """Straight-line: cost less (rate x years held), never below zero and never
    above cost (an asset bought after the as-of day is not depreciated)."""
    years = max(0.0, (as_of - purchase_date.date()).days / 365.25)
    depreciated = min(1.0, max(0.0, (annual_rate_pct or 0) / 100 * years))
    return cost * (1 - depreciated)


def _line(key: str, amount: Optional[float], children: Optional[list] = None, **extra) -> dict:
    return {"key": key, "label": L[key], "amount": None if amount is None else _r(amount),
            "children": children or [], **extra}


def _inventory(uow, as_of: date, target: Currency, cost_ctx: Optional[dict] = None) -> tuple[dict[str, list], dict]:
    """Stock on hand per material on the as-of day, valued at each lot's cost.
    Returns ({material_type: [child rows]}, disclosure)."""
    s = uow.session
    acct = uow.account_uuid
    cutoff = cutoff_for(as_of)
    lots = (
        s.query(
            Inventory.uuid, Material.uuid, Material.name, Material.type, Material.measure_unit,
            func.sum(InventoryEvent.quantity),
        )
        .join(InventoryEvent, InventoryEvent.inventory_uuid == Inventory.uuid)
        .join(Material, Material.uuid == Inventory.material_uuid)
        .filter(
            Inventory.account_uuid == acct,
            InventoryEvent.account_uuid == acct,
            Material.account_uuid == acct,
            Inventory.is_deleted.is_(False),
            InventoryEvent.is_deleted.is_(False),
            InventoryEvent.created_at < cutoff,
            Material.type.in_([MaterialType.RAW_MATERIAL.value, MaterialType.PREPARED.value,
                               MaterialType.PRODUCT.value]),
        )
        .group_by(Inventory.uuid, Material.uuid, Material.name, Material.type, Material.measure_unit)
        .all()
    )
    ctx = cost_ctx or InventoryDomain.new_cost_context(currency=target)
    per_mat: dict[str, dict] = {}
    uncosted_lots = 0
    negative_lots = 0
    for lot_uuid, mu, name, mtype, unit, qty in lots:
        qty = float(qty or 0)
        if abs(qty) < 1e-9:
            continue
        row = per_mat.setdefault(mu, {"material_uuid": mu, "label": {"en": name, "ar": name},
                                      "type": mtype, "type_label": TYPE_LABELS.get(mtype),
                                      "quantity": 0.0, "unit": unit, "amount": 0.0})
        row["quantity"] += qty
        if qty < 0:
            negative_lots += 1
        cost, _ = InventoryDomain._lot_cost_and_quantity(uow=uow, inventory_uuid=lot_uuid, ctx=ctx)
        if cost is None:
            uncosted_lots += 1
            continue
        row["amount"] += qty * cost
    out: dict[str, list] = defaultdict(list)
    for row in sorted(per_mat.values(), key=lambda r: -r["amount"]):
        row["amount"] = _r(row["amount"])
        row["quantity"] = round(row["quantity"], 3)
        out[row["type"]].append(row)
    return out, {"uncosted_lots": uncosted_lots, "negative_lots": negative_lots}


def _fixed_assets(uow, as_of: date, money: _Money) -> list[dict]:
    cutoff = cutoff_for(as_of)
    rows = []
    for fa in (
        uow.session.query(FixedAsset)
        .filter(
            FixedAsset.account_uuid == uow.account_uuid,
            FixedAsset.is_deleted.is_(False),
            FixedAsset.purchase_date < cutoff,
        )
        .all()
    ):
        cost = float(fa.price_per_unit or 0) * float(fa.quantity or 0)
        nbv = net_book_value(cost, fa.annual_depreciation_rate, fa.purchase_date, as_of)
        ccy = (fa.purchase_order_item.currency if fa.purchase_order_item else None) or FIXED_ASSET_DEFAULT_CURRENCY.value
        c_cost = money(cost, ccy, as_of)
        c_nbv = money(nbv, ccy, as_of)
        if c_nbv is None:
            continue
        rows.append({"label": {"en": fa.name, "ar": fa.name}, "amount": _r(c_nbv),
                     "cost": None if c_cost is None else _r(c_cost),
                     "depreciation": None if c_cost is None else _r(c_cost - c_nbv)})
    rows.sort(key=lambda r: -r["amount"])
    return rows


def _supplier_balances(uow, as_of: date, money: _Money) -> list[dict]:
    """Per vendor: value received on its purchase orders, adjusted by the
    supplier debit and credit notes on those lines, minus payouts made on them,
    by the as-of day. Positive = owed to the vendor, negative = paid in advance.
    The notes are the same adjustment lot costing applies
    (adjusted_price_per_unit), so payables and stock value agree."""
    s = uow.session
    acct = uow.account_uuid
    cutoff = cutoff_for(as_of)
    received = (
        s.query(PurchaseOrder.vendor_uuid, PurchaseOrderItem.currency,
                func.sum(PurchaseOrderItem.price_per_unit * PurchaseOrderItem.quantity_received))
        .join(PurchaseOrder, PurchaseOrder.uuid == PurchaseOrderItem.purchase_order_uuid)
        .filter(
            PurchaseOrder.account_uuid == acct,
            PurchaseOrderItem.account_uuid == acct,
            PurchaseOrder.is_deleted.is_(False),
            PurchaseOrderItem.is_deleted.is_(False),
            PurchaseOrderItem.is_fulfilled.is_(True),
            PurchaseOrderItem.fulfilled_at < cutoff,
        )
        .group_by(PurchaseOrder.vendor_uuid, PurchaseOrderItem.currency)
        .all()
    )
    received = list(received)
    for model, sign in ((DebitNoteItem, 1), (CreditNoteItem, -1)):
        received += [
            (vendor, ccy, sign * float(amt or 0))
            for vendor, ccy, amt in (
                s.query(PurchaseOrder.vendor_uuid, model.currency, func.sum(model.amount))
                .join(PurchaseOrderItem, PurchaseOrderItem.uuid == model.purchase_order_item_uuid)
                .join(PurchaseOrder, PurchaseOrder.uuid == PurchaseOrderItem.purchase_order_uuid)
                .filter(
                    model.account_uuid == acct,
                    PurchaseOrderItem.account_uuid == acct,
                    PurchaseOrder.account_uuid == acct,
                    model.is_deleted.is_(False),
                    PurchaseOrderItem.is_deleted.is_(False),
                    PurchaseOrder.is_deleted.is_(False),
                    PurchaseOrderItem.is_fulfilled.is_(True),
                    PurchaseOrderItem.fulfilled_at < cutoff,
                    model.created_at < cutoff,
                )
                .group_by(PurchaseOrder.vendor_uuid, model.currency)
                .all()
            )
        ]
    paid = (
        s.query(PurchaseOrder.vendor_uuid, Payout.currency, func.sum(Payout.amount))
        .join(PurchaseOrder, PurchaseOrder.uuid == Payout.purchase_order_uuid)
        .filter(
            PurchaseOrder.account_uuid == acct,
            Payout.account_uuid == acct,
            PurchaseOrder.is_deleted.is_(False),
            Payout.is_deleted.is_(False),
            Payout.created_at < cutoff,
        )
        .group_by(PurchaseOrder.vendor_uuid, Payout.currency)
        .all()
    )
    bal: dict[str, float] = defaultdict(float)
    for vendor, ccy, amt in received:
        v = money(float(amt or 0), ccy, as_of)
        if v is not None:
            bal[vendor] += v
    for vendor, ccy, amt in paid:
        v = money(float(amt or 0), ccy, as_of)
        if v is not None:
            bal[vendor] -= v
    names = {
        u: (c or n or "")
        for u, c, n in s.query(Vendor.uuid, Vendor.company_name, Vendor.full_name)
        .filter(Vendor.account_uuid == acct, Vendor.uuid.in_(list(bal) or [""]))
        .all()
    }
    return [{"label": {"en": names.get(v, "?"), "ar": names.get(v, "?")}, "amount": _r(a)}
            for v, a in sorted(bal.items(), key=lambda kv: -kv[1]) if abs(a) > MONEY_TOLERANCE]


def _unpaid_expenses(uow, as_of: date, money: _Money) -> float:
    s = uow.session
    acct = uow.account_uuid
    cutoff = cutoff_for(as_of)
    paid_sub = (
        s.query(Payout.expense_uuid.label("eu"), func.sum(Payout.amount).label("paid"))
        .filter(Payout.account_uuid == acct, Payout.is_deleted.is_(False),
                Payout.expense_uuid.isnot(None), Payout.created_at < cutoff)
        .group_by(Payout.expense_uuid)
        .subquery()
    )
    total = 0.0
    for amount, ccy, paid in (
        s.query(Expense.amount, Expense.currency, func.coalesce(paid_sub.c.paid, 0))
        .outerjoin(paid_sub, paid_sub.c.eu == Expense.uuid)
        .filter(Expense.account_uuid == acct, Expense.is_deleted.is_(False), Expense.created_at < cutoff)
        .all()
    ):
        due = float(amount or 0) - float(paid or 0)
        if due > MONEY_TOLERANCE:
            v = money(due, ccy, as_of)
            total += v or 0.0
    return total


def _current_year_profit(uow, as_of: date, target: Currency) -> tuple[float, dict]:
    """The income statement's operating profit from 1 January to as_of, so the
    two reports always agree: sales and traced cost of goods sold, customer
    debit notes, and every expense by category."""
    from app.domains.reporting.income_statement import operating_profit_between  # imports this module

    return operating_profit_between(uow, date_from=date(as_of.year, 1, 1), date_to=as_of, target=target)


def build_balance_sheet(uow, *, as_of: date, target: Currency, cash: float = 0.0, debt: float = 0.0) -> dict:
    money = _Money(uow, target)

    receivables = build_customer_balances(uow, as_of=as_of, target=target)
    stock, stock_note = _inventory(uow, as_of, target)
    raw = stock.get(MaterialType.RAW_MATERIAL.value, [])
    finished = stock.get(MaterialType.PREPARED.value, []) + stock.get(MaterialType.PRODUCT.value, [])
    finished.sort(key=lambda r: -r["amount"])
    fixed = _fixed_assets(uow, as_of, money)
    suppliers = _supplier_balances(uow, as_of, money)
    payables = [r for r in suppliers if r["amount"] > 0]
    advances = [{**r, "amount": -r["amount"]} for r in suppliers if r["amount"] < 0]
    unpaid = _unpaid_expenses(uow, as_of, money)

    assets = [
        _line("cash", cash, entered=True),
        _line("receivables", receivables["totals"]["balance"]),
        _line("raw", sum(r["amount"] for r in raw), raw),
        _line("finished", sum(r["amount"] for r in finished), finished),
        _line("fixed", sum(r["amount"] for r in fixed), fixed),
    ]
    if advances:
        assets.append(_line("advances", sum(r["amount"] for r in advances), advances))
    liabilities = [
        _line("payables", sum(r["amount"] for r in payables), payables),
        _line("unpaid_expenses", unpaid),
        _line("debt", debt, entered=True),
    ]
    total_assets = sum(x["amount"] for x in assets)
    total_liabilities = sum(x["amount"] for x in liabilities)
    equity_total = total_assets - total_liabilities
    profit, profit_breakdown = _current_year_profit(uow, as_of, target)
    equity = [
        _line("profit", profit, breakdown=profit_breakdown),
        _line("capital", equity_total - profit),
    ]

    sections = [
        {"key": "assets", "label": L["assets"], "lines": assets,
         "total": {"label": L["total_assets"], "amount": _r(total_assets)}},
        {"key": "liabilities", "label": L["liabilities"], "lines": liabilities,
         "total": {"label": L["total_liabilities"], "amount": _r(total_liabilities)}},
        {"key": "equity", "label": L["equity"], "lines": equity,
         "total": {"label": L["total_equity"], "amount": _r(equity_total)}},
    ]

    # the same sheet flattened to label/amount rows, for the Excel export
    rows = []
    for sec in sections:
        rows.append({"line": sec["label"], "amount": None})
        for ln in sec["lines"]:
            rows.append({"line": {k: "    " + v for k, v in ln["label"].items()}, "amount": ln["amount"]})
            for ch in ln["children"]:
                rows.append({"line": {k: "        " + v for k, v in ch["label"].items()}, "amount": ch["amount"]})
        rows.append({"line": sec["total"]["label"], "amount": sec["total"]["amount"]})
    rows.append({"line": L["total_le"], "amount": _r(total_liabilities + equity_total)})

    unconverted = money.disclosure()
    for part in (receivables["unconverted"],):
        if part.get("count"):
            unconverted["count"] += part["count"]
            for k, v in part["by_currency"].items():
                unconverted["by_currency"][k] = _r(unconverted["by_currency"].get(k, 0) + v)

    return {
        "report": REPORT_ID,
        "target_currency": target.value,
        "filters": {"as_of": as_of.isoformat(), "cash": _r(cash), "debt": _r(debt)},
        "sections": sections,
        "total_liabilities_and_equity": _r(total_liabilities + equity_total),
        "stock": stock_note,
        "columns": [
            _col("line", "text", "Line", "البند"),
            _col("amount", "money", "Amount", "المبلغ"),
        ],
        "rows": rows,
        "totals": {},
        "unconverted": unconverted,
    }
