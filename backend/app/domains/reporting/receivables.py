"""Receivable items as of a date: the shared base of the three receivables reports.

Every invoice, plus every standalone debit or credit note (one not tied to an
invoice line), with what it was worth, what had been settled and what was still
open AT THE END OF the as-of day. Anything recorded after that day is ignored, so a
report run for 30 Sept today gives the same numbers it would have given on 30 Sept.

Why not reuse Invoice.net_amount_due or Customer.balance_per_currency:
  - both read "now", with no cut-off, so they cannot answer "as of".
  - Customer._calculate_balance_per_currency adds an invoice's net due AND the
    amount due of every debit/credit note carrying that customer. A note raised
    against an invoice line carries the customer too (debit_note_item domain sets
    it), and is already inside the invoice's adjusted total, so it is counted twice
    there. Here a note tied to an invoice line belongs to that invoice only, and
    only notes with no invoice line stand alone.

The arithmetic per invoice is the same as Invoice.net_amount_due:
  adjusted = lines + debit notes - credit notes (on its lines)
  settled  = direct payments - payouts on its credit notes + payments on its debit notes
  open     = adjusted - settled
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy import and_, func

from models.common import (
    MONEY_TOLERANCE,
    CreditNoteItem,
    Customer,
    CustomerOrder,
    CustomerOrderItem,
    DebitNoteItem,
    Invoice,
    InvoiceItem,
    Payment,
    Payout,
)

KIND_INVOICE = "invoice"
KIND_DEBIT_NOTE = "debit_note"
KIND_CREDIT_NOTE = "credit_note"


@dataclass
class CustomerInfo:
    uuid: str
    name: str
    category: str
    phone: str
    is_deleted: bool


@dataclass
class ReceivableItem:
    kind: str
    uuid: str
    number: Optional[int]          # invoice number; notes have none
    customer_uuid: str
    date: datetime                 # invoice / note date: what aging counts from
    due_date: Optional[datetime]
    currency: str
    original: float                # lines + adjustments; negative for a credit note
    settled: float                 # payments in (or payouts out, for a credit note)
    notes: Optional[str] = None

    @property
    def open_amount(self) -> float:
        return self.original - self.settled

    @property
    def is_open(self) -> bool:
        return abs(self.open_amount) > MONEY_TOLERANCE

    def days_outstanding(self, as_of: date) -> int:
        return max(0, (as_of - self.date.date()).days)


def cutoff_for(as_of: date) -> datetime:
    """Exclusive upper bound: the start of the day after `as_of`."""
    return datetime.combine(as_of + timedelta(days=1), time.min)


def invoice_is_live():
    """The invoice and the order behind it both still exist. Deleting an order
    did not delete its invoice until 2026-07-16 (7735872), so checking the
    invoice alone counts orders the business deleted: 9 such invoices were 38%
    of one company's receivables. Customer balances and the dashboards skip
    deleted orders too."""
    return and_(
        Invoice.is_deleted.is_(False),
        Invoice.customer_order.has(CustomerOrder.is_deleted.is_(False)),
    )


def customer_display_name(c) -> str:
    company = (c.company_name or "").strip()
    person = (c.full_name or "").strip()
    if company and person and company != person:
        return f"{company} ({person})"
    return company or person


def load_customers(uow) -> dict[str, CustomerInfo]:
    """Every customer of the tenant, deleted ones too: a deleted customer can still
    owe money, and a receivables report must not hide that."""
    rows = (
        uow.session.query(
            Customer.uuid, Customer.company_name, Customer.full_name,
            Customer.category, Customer.phone_number, Customer.is_deleted,
        )
        .filter(Customer.account_uuid == uow.account_uuid)
        .all()
    )
    return {
        r.uuid: CustomerInfo(
            uuid=r.uuid,
            name=customer_display_name(r),
            category=r.category or "",
            phone=r.phone_number or "",
            is_deleted=bool(r.is_deleted),
        )
        for r in rows
    }


def _sum_by(query, key_col, amount_col) -> dict[str, float]:
    return {
        k: float(v or 0)
        for k, v in query.with_entities(key_col, func.coalesce(func.sum(amount_col), 0))
        .group_by(key_col)
        .all()
    }


def load_items(uow, as_of: date, customer_uuids: Optional[set[str]] = None) -> list[ReceivableItem]:
    """All receivable items dated on or before `as_of`, open or not.

    `customer_uuids` narrows the result (None = every customer). Each aggregate is
    one grouped query, so the cost is a handful of queries however many invoices
    the tenant has. Raw session queries bypass tenant scoping, so every one names
    account_uuid itself.
    """
    s = uow.session
    acct = uow.account_uuid
    cutoff = cutoff_for(as_of)

    inv_q = s.query(Invoice).filter(
        Invoice.account_uuid == acct,
        invoice_is_live(),
        Invoice.created_at < cutoff,
    )
    if customer_uuids is not None:
        inv_q = inv_q.filter(Invoice.customer_uuid.in_(customer_uuids))
    invoices = inv_q.with_entities(
        Invoice.uuid, Invoice.invoice_number, Invoice.customer_uuid,
        Invoice.created_at, Invoice.due_date, Invoice.currency, Invoice.notes,
    ).all()
    inv_ids = [i.uuid for i in invoices]

    lines: dict[str, float] = {}
    debit_adj: dict[str, float] = {}
    credit_adj: dict[str, float] = {}
    direct_paid: dict[str, float] = {}
    payouts: dict[str, float] = {}
    debit_paid: dict[str, float] = {}

    if inv_ids:
        live_lines = s.query(InvoiceItem).filter(
            InvoiceItem.account_uuid == acct,
            InvoiceItem.is_deleted.is_(False),
            InvoiceItem.invoice_uuid.in_(inv_ids),
            # a line added to an older invoice after the as-of day did not
            # exist on that day
            InvoiceItem.created_at < cutoff,
        )
        lines = _sum_by(
            live_lines.join(CustomerOrderItem, CustomerOrderItem.uuid == InvoiceItem.customer_order_item_uuid),
            InvoiceItem.invoice_uuid,
            InvoiceItem.price_per_unit * CustomerOrderItem.quantity,
        )

        dn = live_lines.join(DebitNoteItem, DebitNoteItem.invoice_item_uuid == InvoiceItem.uuid).filter(
            DebitNoteItem.account_uuid == acct,
            DebitNoteItem.is_deleted.is_(False),
            DebitNoteItem.created_at < cutoff,
        )
        debit_adj = _sum_by(dn, InvoiceItem.invoice_uuid, DebitNoteItem.amount)
        debit_paid = _sum_by(
            dn.join(Payment, Payment.debit_note_item_uuid == DebitNoteItem.uuid).filter(
                Payment.account_uuid == acct,
                Payment.is_deleted.is_(False),
                Payment.created_at < cutoff,
            ),
            InvoiceItem.invoice_uuid,
            Payment.amount,
        )

        cn = live_lines.join(CreditNoteItem, CreditNoteItem.invoice_item_uuid == InvoiceItem.uuid).filter(
            CreditNoteItem.account_uuid == acct,
            CreditNoteItem.is_deleted.is_(False),
            CreditNoteItem.created_at < cutoff,
        )
        credit_adj = _sum_by(cn, InvoiceItem.invoice_uuid, CreditNoteItem.amount)
        payouts = _sum_by(
            cn.join(Payout, Payout.credit_note_item_uuid == CreditNoteItem.uuid).filter(
                Payout.account_uuid == acct,
                Payout.is_deleted.is_(False),
                Payout.created_at < cutoff,
            ),
            InvoiceItem.invoice_uuid,
            Payout.amount,
        )

        direct_paid = _sum_by(
            s.query(Payment).filter(
                Payment.account_uuid == acct,
                Payment.is_deleted.is_(False),
                Payment.created_at < cutoff,
                Payment.invoice_uuid.in_(inv_ids),
            ),
            Payment.invoice_uuid,
            Payment.amount,
        )

    items: list[ReceivableItem] = []
    for inv in invoices:
        u = inv.uuid
        items.append(
            ReceivableItem(
                kind=KIND_INVOICE,
                uuid=u,
                number=inv.invoice_number,
                customer_uuid=inv.customer_uuid,
                date=inv.created_at,
                due_date=inv.due_date,
                currency=inv.currency,
                original=lines.get(u, 0.0) + debit_adj.get(u, 0.0) - credit_adj.get(u, 0.0),
                settled=direct_paid.get(u, 0.0) - payouts.get(u, 0.0) + debit_paid.get(u, 0.0),
                notes=inv.notes,
            )
        )

    # Standalone notes: raised on the customer directly, not on an invoice line.
    def _standalone(model):
        q = s.query(model).filter(
            model.account_uuid == acct,
            model.is_deleted.is_(False),
            model.created_at < cutoff,
            model.invoice_item_uuid.is_(None),
            model.customer_uuid.isnot(None),
        )
        if customer_uuids is not None:
            q = q.filter(model.customer_uuid.in_(customer_uuids))
        return q

    dn_rows = _standalone(DebitNoteItem).with_entities(
        DebitNoteItem.uuid, DebitNoteItem.customer_uuid, DebitNoteItem.created_at,
        DebitNoteItem.currency, DebitNoteItem.amount, DebitNoteItem.notes,
    ).all()
    dn_paid = _sum_by(
        s.query(Payment).filter(
            Payment.account_uuid == acct,
            Payment.is_deleted.is_(False),
            Payment.created_at < cutoff,
            Payment.debit_note_item_uuid.in_([r.uuid for r in dn_rows] or [""]),
        ),
        Payment.debit_note_item_uuid,
        Payment.amount,
    )
    for r in dn_rows:
        items.append(ReceivableItem(
            kind=KIND_DEBIT_NOTE, uuid=r.uuid, number=None, customer_uuid=r.customer_uuid,
            date=r.created_at, due_date=None, currency=r.currency,
            original=float(r.amount or 0), settled=dn_paid.get(r.uuid, 0.0), notes=r.notes,
        ))

    cn_rows = _standalone(CreditNoteItem).with_entities(
        CreditNoteItem.uuid, CreditNoteItem.customer_uuid, CreditNoteItem.created_at,
        CreditNoteItem.currency, CreditNoteItem.amount, CreditNoteItem.notes,
    ).all()
    cn_paid = _sum_by(
        s.query(Payout).filter(
            Payout.account_uuid == acct,
            Payout.is_deleted.is_(False),
            Payout.created_at < cutoff,
            Payout.credit_note_item_uuid.in_([r.uuid for r in cn_rows] or [""]),
        ),
        Payout.credit_note_item_uuid,
        Payout.amount,
    )
    for r in cn_rows:
        # A credit note is money we owe the customer: negative on their account
        # until it is paid out to them.
        items.append(ReceivableItem(
            kind=KIND_CREDIT_NOTE, uuid=r.uuid, number=None, customer_uuid=r.customer_uuid,
            date=r.created_at, due_date=None, currency=r.currency,
            original=-float(r.amount or 0), settled=-cn_paid.get(r.uuid, 0.0), notes=r.notes,
        ))

    return items


def last_payment_dates(uow, as_of: date) -> dict[str, datetime]:
    """Latest payment per customer on or before `as_of`, through an invoice or a
    debit note."""
    s = uow.session
    acct = uow.account_uuid
    cutoff = cutoff_for(as_of)
    out: dict[str, datetime] = {}

    via_invoice = (
        s.query(Invoice.customer_uuid, func.max(Payment.created_at))
        .join(Payment, Payment.invoice_uuid == Invoice.uuid)
        .filter(
            Invoice.account_uuid == acct,
            Payment.account_uuid == acct,
            invoice_is_live(),
            Payment.is_deleted.is_(False),
            Payment.created_at < cutoff,
        )
        .group_by(Invoice.customer_uuid)
        .all()
    )
    via_note = (
        s.query(DebitNoteItem.customer_uuid, func.max(Payment.created_at))
        .join(Payment, Payment.debit_note_item_uuid == DebitNoteItem.uuid)
        .filter(
            DebitNoteItem.account_uuid == acct,
            Payment.account_uuid == acct,
            DebitNoteItem.is_deleted.is_(False),
            Payment.is_deleted.is_(False),
            Payment.created_at < cutoff,
            DebitNoteItem.customer_uuid.isnot(None),
        )
        .group_by(DebitNoteItem.customer_uuid)
        .all()
    )
    for cust, at in list(via_invoice) + list(via_note):
        if at and (cust not in out or at > out[cust]):
            out[cust] = at
    return out
