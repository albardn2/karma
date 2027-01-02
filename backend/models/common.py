import uuid
from datetime import datetime, timezone
from geoalchemy2 import Geometry


import bcrypt
from sqlalchemy import create_engine, Column, String, DateTime, Text, Float, JSON, select, exists, and_, case, \
    CheckConstraint, false, true, func, literal, cast
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import declarative_base, sessionmaker, validates, aliased
import uuid
from datetime import datetime
from sqlalchemy import (
    create_engine,
    Column,
    String,
    DateTime,
    Date,
    Text,
    Float,
    Boolean,
    ForeignKey,
    Integer,
    Time,
)
from sqlalchemy.orm import backref, relationship
from sqlalchemy import UniqueConstraint, Index, text
from models.base import Base

# Half a cent. Every money column here is DOUBLE PRECISION, so a balance settled
# in instalments does not land bit-exactly on zero: 100 paid as 4.10 + 4.10 + 4.10
# leaves 1.8e-15, and about half of such cases land NEGATIVE. An exact `== 0`
# test therefore leaves fully-paid invoices reading unpaid, and a `< 0`
# overpayment guard rejects the payment that settles them.
#
# This is the threshold for "the same amount of money": anything a real currency
# can express (one cent) stays visible, while float dust is absorbed. Same idea
# and same magnitude as TransactionDomain.MONEY_TOLERANCE.
MONEY_TOLERANCE = 0.005


class Account(Base):
    """A tenant: one company using the system. Every business row carries
    account_uuid, and all reads/writes are scoped to it (see AbstractRepository)."""
    __tablename__ = 'account'

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    company_name = Column(String(256), nullable=False)
    email = Column(String(120), nullable=True)
    phone_number = Column(String(256), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    is_deleted = Column(Boolean, default=False)
    # platform-owner (superuser) managed:
    is_blocked = Column(Boolean, nullable=False, default=False)
    # New companies arrive unverified: they can sign in, but every resource
    # endpoint refuses them and both clients show a notice instead of the app,
    # until a platform owner flips this. Existing accounts were grandfathered to
    # true by the migration that added it — see d5a17c93e8b4.
    is_verified = Column(Boolean, nullable=False, default=False, server_default=false())
    # WHEN the account was admitted, and therefore the day of the month it is
    # billed on — see app/domains/billing. Stamped the first time is_verified
    # becomes true and never overwritten, because the whole monthly grid hangs off
    # it: moving it would re-open periods already charged or skip ones that were
    # not. Null while unverified, which is also never billed.
    verified_at = Column(DateTime, nullable=True)
    subscription_rate = Column(Float, nullable=True)   # per month
    subscription_currency = Column(String(10), nullable=True)
    # 'flat' = rate per month; 'per_user' = rate x active users per month
    subscription_type = Column(String(20), nullable=False, default='flat')
    # platform-managed feature cap for the WHOLE tenant (same shape as user
    # permissions: {modules, endpoints}); NULL = all features enabled. Binds
    # every user of the account including its admins.
    permissions = Column(MutableDict.as_mutable(JSONB), nullable=True)


class PlatformSetting(Base):
    """Platform-level key/value settings (superuser console). e.g.
    'default_account_permissions': the feature cap stamped onto NEW accounts
    at signup (existing accounts are not affected by later changes)."""
    __tablename__ = 'platform_setting'

    key = Column(String(64), primary_key=True)
    value = Column(MutableDict.as_mutable(JSONB), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AccountLedgerEntry(Base):
    """Platform-level subscription ledger per account (NOT tenant data —
    accessed only through the superuser console with an unscoped UoW).
    Signed amounts: payments positive, monthly charges negative,
    manual adjustments either. Balance = SUM(amount) per currency."""
    __tablename__ = 'account_ledger_entry'

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    entry_type = Column(String(20), nullable=False)  # payment | charge | adjustment
    amount = Column(Float, nullable=False)           # signed
    currency = Column(String(10), nullable=False)
    period = Column(String(7), nullable=True)        # 'YYYY-MM' for charges
    # The half-open window a CHARGE covers, [period_start, period_end). Monthly,
    # anchored on the account's creation date — an account created on the 18th is
    # billed 18th-to-18th — so these deliberately do not line up with calendar
    # months. Null on payments and adjustments, which cover nothing. The daily job
    # decides what to bill by comparing these against the account's own monthly
    # grid, so a charge without them is invisible to it; see migration
    # e7b41d20fa96, which backfilled the existing rows for exactly that reason.
    period_start = Column(Date, nullable=True)
    period_end = Column(Date, nullable=True)
    notes = Column(Text, nullable=True)
    # Which charge this PAYMENT settles. Null on a charge or an adjustment (a CHECK
    # enforces that), and null on a payment received on account but not yet applied
    # to a period. Several partial payments may point at one charge; a single payment
    # settles a single charge, exactly as payment.invoice_uuid works on the customer
    # side — a company paying three months records three payments.
    settles_charge_uuid = Column(
        String(36), ForeignKey('account_ledger_entry.uuid'), nullable=True, index=True
    )
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    is_deleted = Column(Boolean, default=False)

    # payments pointing at this charge; `remote_side` because the FK is on this
    # same table and SQLAlchemy cannot otherwise tell which end is which
    settling_payments = relationship(
        "AccountLedgerEntry",
        backref=backref("settled_charge", remote_side=[uuid]),
        foreign_keys=[settles_charge_uuid],
    )


class User(Base):
    __tablename__ = 'user'

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    username = Column(String(50), nullable=False, unique=True)
    first_name = Column(String(50), nullable=False)
    last_name = Column(String(50), nullable=False)
    password = Column(String(128), nullable=False)
    rfid_token = Column(String(128), nullable=True, unique=True)
    email = Column(String(120), nullable=True, unique=True)
    permission_scope = Column(String(256), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    phone_number = Column(String(256), nullable=True)
    language = Column(String(10), nullable=True)
    # fine-grained ACL for non-admin users: {"modules": [...], "endpoints":
    # {resource: [crud actions]}}. NULL = legacy role-scope behavior.
    permissions = Column(MutableDict.as_mutable(JSONB), nullable=True)
    is_deleted = Column(Boolean, default=False)
    # Deactivation: a reversible "may not sign in" switch, deliberately
    # separate from is_deleted so somebody can be suspended (leave of
    # absence, lost device, offboarding under review) without erasing them
    # or freeing up their username. Enforced at login, at refresh, and —
    # because the request chokepoint re-reads this row on every request —
    # on already-issued tokens, so live sessions die immediately.
    is_active = Column(Boolean, nullable=False, default=True, server_default=true())
    # location tracking master switch — whether THIS user is tracked at all.
    # The publish cadence is no longer per-user: it lives on the global
    # LocationTrackingConfig (super-admin), applied to everyone.
    track_location = Column(Boolean, nullable=False, default=False, server_default=false())

    # Method to set password securely
    def set_password(self, plaintext_password):
        hashed_pw = bcrypt.hashpw(
            plaintext_password.encode('utf-8'),
            bcrypt.gensalt()
        )
        self.password = hashed_pw.decode('utf-8')

    # Method to verify password securely
    def verify_password(self, plaintext_password):
        return bcrypt.checkpw(
            plaintext_password.encode('utf-8'),
            self.password.encode('utf-8')
        )

    @property
    def is_admin(self):
        scopes= self.permission_scope.split(",")
        return any(scope in ["admin", "superuser"] for scope in scopes)

    @property
    def is_superuser(self):
        return "superuser" in (self.permission_scope or "").split(",")


class CustomerTagEvent(Base):
    """Append-only log of a customer's tag changes, one row per (key) that
    changed in a single save.

    Tags are single-valued per key (the DTO enforces it), so a change to key
    `interest` is fully described by old_value -> new_value. NULL on either side
    is meaningful and distinct from a bare key present with no value:
      * old_value NULL, new_value 'interested'      -> the key was ADDED
      * old_value 'interested', new_value 'not_..'  -> the value CHANGED
      * old_value 'interested', new_value NULL       -> the key was REMOVED
    A bare key (no colon, e.g. 'vip') present is recorded with value '' — the
    tag validator forbids an empty value on a key:value tag, so '' can only
    ever mean "bare key present", never collides with a real value.

    Never mutated or deleted (not even when the customer is soft-deleted): it is
    the historical record the transition analytics count over.
    """
    __tablename__ = "customer_tag_event"
    # Composite indexes matching the two read paths, declared here (not as
    # per-column index=True) so the model agrees with migration e5b1c9a743d2 —
    # otherwise `alembic revision --autogenerate` would try to drop these and add
    # single-column ones, degrading both queries to seq scans.
    __table_args__ = (
        Index('ix_customer_tag_event_account_key_created', 'account_uuid', 'key', 'created_at'),
        Index('ix_customer_tag_event_customer_created', 'customer_uuid', 'created_at'),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False)
    customer_uuid = Column(String(36), ForeignKey('customer.uuid'), nullable=False)
    # who made the change (the JWT identity); nullable for system/backfill paths
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    # correlates every key that changed in ONE save, so a per-customer timeline
    # can group "these three keys changed together"
    change_group_uuid = Column(String(36), nullable=False)
    key = Column(String(64), nullable=False)
    old_value = Column(String(64), nullable=True)
    new_value = Column(String(64), nullable=True)


class Customer(Base):
    __tablename__ = "customer"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    email_address = Column(String(120), nullable=True)
    company_name = Column(String(120), nullable=False)
    full_name = Column(String(120), nullable=False)  # for person
    phone_number = Column(String(50), nullable=False)
    full_address = Column(Text, nullable=False)
    business_cards = Column(Text, nullable=True)  # URL(s) or file path(s)
    notes = Column(Text, nullable=True)
    category = Column(String(120), nullable=False)  # e.g., roastery, cafe, etc.
    # free-form labels, each "key" or "key:value" (validated at the DTO);
    # plain strings so "vip" and "region:malki" filter with the same operators
    tags = Column(ARRAY(String), nullable=False, default=list, server_default='{}')
    coordinates = Column(Geometry("POINT", srid=4326), nullable=True)
    # When a rep last stood at this customer's door, denormalised off trip_stop
    # so "who hasn't been seen lately" is a column read rather than a scan of
    # every stop the customer has ever had. (No index yet — nothing queries
    # these columns; add a composite one alongside the first read path.)
    #   last_stop           — the last completed stop, whatever came of it
    #   last_effective_stop — the last one that actually reached the customer,
    #                         i.e. any outcome outside the skipped:* family
    # Both NULL until a stop completes. They are DERIVED: the trip-stop operator
    # is the only writer, so nothing else should set them.
    last_stop = Column(DateTime, nullable=True)
    last_effective_stop = Column(DateTime, nullable=True)
    is_deleted = Column(Boolean, default=False)

    # relations
    orders = relationship("CustomerOrder", back_populates="customer")
    debit_note_items = relationship("DebitNoteItem", back_populates="customer")
    credit_note_items = relationship("CreditNoteItem", back_populates="customer")
    trip_stops = relationship("TripStop", back_populates="customer")

    def _calculate_balance_per_currency(self, currency):
        order_total = 0
        for order in self.orders:
            if order.is_deleted:
                continue
            invoices = order.invoices
            for invoice in invoices:
                if not invoice.is_deleted and invoice.currency == currency:
                    order_total += invoice.net_amount_due

        debit_note_total = 0
        for dni in self.debit_note_items:
            if not dni.is_deleted and dni.currency == currency:
                debit_note_total += dni.amount_due

        credit_note_total = 0
        for cni in self.credit_note_items:
            if not cni.is_deleted and cni.currency == currency:
                credit_note_total += cni.amount_due

        return order_total + debit_note_total - credit_note_total
    @property
    def balance_per_currency(self) -> dict[str, float]:
        currencies = ["USD", "SYP"]
        return {currency: self._calculate_balance_per_currency(currency) for currency in currencies}



    def __repr__(self):
        return (
            f"<Customer(uuid={self.uuid}, email_address={self.email_address}, "
            f"full_name={self.full_name}, category={self.category})>"
        )


class CustomerOrder(Base):
    __tablename__ = "customer_order"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    customer_uuid = Column(String(36), ForeignKey("customer.uuid"), nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    is_deleted = Column(Boolean, default=False)
    trip_stop_uuid = Column(String(36), ForeignKey("trip_stop.uuid"), nullable=True)

    # relations
    customer_order_items = relationship("CustomerOrderItem", back_populates="customer_order")
    invoices = relationship("Invoice", back_populates="customer_order")
    customer = relationship("Customer", back_populates="orders")
    trip_stop = relationship("TripStop", back_populates="customer_orders")

    @hybrid_property
    def currency(self):
        # return the currency of the first invoice, or None if no invoices exist
        for inv in self.invoices:
            if not inv.is_deleted:
                return inv.currency
        return None
    @hybrid_property
    def is_fulfilled(self):
        # all non-deleted items have a fulfilled_at timestamp
        return all(
            item.fulfilled_at is not None
            for item in self.customer_order_items
            if not item.is_deleted
        )

    @is_fulfilled.expression
    def is_fulfilled(cls):
        # true if no non-deleted item is lacking fulfilled_at
        return ~exists(
            select(1).where(
                CustomerOrderItem.customer_order_uuid == cls.uuid,
                CustomerOrderItem.is_deleted.is_(False),
                CustomerOrderItem.fulfilled_at.is_(None)
            )
        )

    @hybrid_property
    def fulfilled_at(self):
        if not self.is_fulfilled:
            return None
        dates = [
            item.fulfilled_at
            for item in self.customer_order_items
            if item.fulfilled_at is not None and not item.is_deleted
        ]
        return max(dates) if dates else None

    @fulfilled_at.expression
    def fulfilled_at(cls):
        # latest fulfilled_at among non-deleted items
        return (
            select(func.max(CustomerOrderItem.fulfilled_at))
            .where(
                CustomerOrderItem.customer_order_uuid == cls.uuid,
                CustomerOrderItem.is_deleted.is_(False),
                CustomerOrderItem.fulfilled_at.isnot(None)
            )
            .scalar_subquery()
        )

    @hybrid_property
    def is_paid(self):
        return all(
            inv.is_paid
            for inv in self.invoices
            if not inv.is_deleted
        )

    @is_paid.expression
    def is_paid(cls):
        # true if no non-deleted invoice is unpaid
        return ~exists(
            select(1).where(
                Invoice.customer_order_uuid == cls.uuid,
                Invoice.is_deleted.is_(False),
                Invoice.is_paid.is_(False)
            )
        )

    @hybrid_property
    def is_overdue(self):
        return any(
            inv.is_overdue
            for inv in self.invoices
            if not inv.is_deleted
        )

    @is_overdue.expression
    def is_overdue(cls):
        # true if exists a non-deleted, overdue invoice
        return exists(
            select(1).where(
                Invoice.customer_order_uuid == cls.uuid,
                Invoice.is_deleted.is_(False),
                Invoice.is_overdue.is_(True)
            )
        )

    @hybrid_property
    def total_adjusted_amount(self):
        return sum(
            inv.total_adjusted_amount
            for inv in self.invoices
            if not inv.is_deleted
        )

    @total_adjusted_amount.expression
    def total_adjusted_amount(cls):
        # sum of all invoices' adjusted amounts
        return (
            select(func.coalesce(func.sum(Invoice.total_adjusted_amount), 0))
            .where(
                Invoice.customer_order_uuid == cls.uuid,
                Invoice.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

    @hybrid_property
    def net_amount_due(self):
        return sum(
            inv.net_amount_due
            for inv in self.invoices
            if not inv.is_deleted
        )

    @net_amount_due.expression
    def net_amount_due(cls):
        # sum of net due across invoices
        return (
            select(func.coalesce(func.sum(Invoice.net_amount_due), 0))
            .where(
                Invoice.customer_order_uuid == cls.uuid,
                Invoice.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

    @hybrid_property
    def net_amount_paid(self):
        return sum(
            inv.net_amount_paid
            for inv in self.invoices
            if not inv.is_deleted
        )

    @net_amount_paid.expression
    def net_amount_paid(cls):
        # sum of net paid across invoices
        return (
            select(func.coalesce(func.sum(Invoice.net_amount_paid), 0))
            .where(
                Invoice.customer_order_uuid == cls.uuid,
                Invoice.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

class CustomerOrderItem(Base):
    __tablename__ = "customer_order_item"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    customer_order_uuid = Column(String(36), ForeignKey("customer_order.uuid"), nullable=False)
    quantity = Column(Integer, nullable=False)
    unit = Column(String(120), nullable=False)
    material_uuid = Column(String(36), ForeignKey("material.uuid"), nullable=False)
    is_fulfilled = Column(Boolean, default=False)
    fulfilled_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    is_deleted = Column(Boolean, default=False)

    # relations
    customer_order = relationship("CustomerOrder", back_populates="customer_order_items")
    material = relationship("Material", back_populates="customer_order_items")
    invoice_item = relationship("InvoiceItem", back_populates="customer_order_item", uselist=False)
    inventory_events = relationship("InventoryEvent", back_populates="customer_order_item")
    debit_note_items = relationship("DebitNoteItem", back_populates="customer_order_item")
    credit_note_items = relationship("CreditNoteItem", back_populates="customer_order_item")

    def __repr__(self):
        return (
            f"<CustomerOrderItem(uuid={self.uuid}, material_name={self.material.name}, "
            f"quantity={self.quantity})>"
        )

    @hybrid_property
    def material_name(self):
        return self.material.name

# ------------------------------
# Invoice & Payment Models
# ------------------------------

class Invoice(Base):
    __tablename__ = "invoice"
    __table_args__ = (
        UniqueConstraint('account_uuid', 'invoice_number', name='uq_invoice_account_number'),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    # 1, 2, 3, ... per company, the number printed on the invoice; handed out by
    # InvoiceNumberCounter so two checkouts at the same moment never share one
    invoice_number = Column(Integer, nullable=False)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    customer_uuid = Column(String(36), ForeignKey("customer.uuid"), nullable=False)
    customer_order_uuid = Column(String(36), ForeignKey("customer_order.uuid"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    currency = Column(String(120), nullable=False)
    # status = Column(String(120), nullable=False)  # e.g., void, pending, paid, etc.
    # paid_at = Column(DateTime, nullable=True)
    due_date = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)
    is_deleted = Column(Boolean, default=False)

    # relations
    customer_order = relationship("CustomerOrder", back_populates="invoices")
    invoice_items = relationship("InvoiceItem", back_populates="invoice")
    payments = relationship("Payment", back_populates="invoice")

    @hybrid_property
    def paid_at(self):
        if self.status != "paid":
            return None
        return max(
            payment.created_at
            for payment in self.payments
            if not payment.is_deleted
        )

    @paid_at.expression
    def paid_at(cls):
        return (
            select(func.max(Payment.created_at))
            .where(
                Payment.invoice_uuid == cls.uuid,
                Payment.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

    @hybrid_property
    def total_amount(self):
        return sum(
            item.total_price
            for item in self.invoice_items
            if not item.is_deleted
        )

    @total_amount.expression
    def total_amount(cls):
        return (
            select(func.coalesce(func.sum(InvoiceItem.total_price), 0))
            .where(
                InvoiceItem.invoice_uuid == cls.uuid,
                InvoiceItem.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

    @hybrid_property
    def total_adjusted_amount(self):
        debit = sum(
            dni.amount
            for item in self.invoice_items
            for dni in item.debit_note_items
            if not dni.is_deleted
        )
        credit = sum(
            cni.amount
            for item in self.invoice_items
            for cni in item.credit_note_items
            if not cni.is_deleted
        )
        return self.total_amount + debit - credit

    @total_adjusted_amount.expression
    def total_adjusted_amount(cls):
        debit_sum = (
            select(func.coalesce(func.sum(DebitNoteItem.amount), 0))
            .select_from(InvoiceItem)
            .join(DebitNoteItem, DebitNoteItem.invoice_item_uuid == InvoiceItem.uuid)
            .where(
                InvoiceItem.invoice_uuid == cls.uuid,
                InvoiceItem.is_deleted.is_(False),
                DebitNoteItem.is_deleted.is_(False)
            )
            .scalar_subquery()
        )
        credit_sum = (
            select(func.coalesce(func.sum(CreditNoteItem.amount), 0))
            .select_from(InvoiceItem)
            .join(CreditNoteItem, CreditNoteItem.invoice_item_uuid == InvoiceItem.uuid)
            .where(
                InvoiceItem.invoice_uuid == cls.uuid,
                InvoiceItem.is_deleted.is_(False),
                CreditNoteItem.is_deleted.is_(False)
            )
            .scalar_subquery()
        )
        return cls.total_amount + debit_sum - credit_sum

    @hybrid_property
    def net_amount_paid(self):
        direct = sum(
            payment.amount
            for payment in self.payments
            if not payment.is_deleted
        )
        payouts = sum(
            payout.amount
            for item in self.invoice_items
            for cni in item.credit_note_items
            for payout in cni.payouts
            if not (item.is_deleted or cni.is_deleted or payout.is_deleted)
        )
        debit_pay = sum(
            payment.amount
            for item in self.invoice_items
            for dni in item.debit_note_items
            for payment in dni.payments
            if not (item.is_deleted or dni.is_deleted or payment.is_deleted)
        )
        return direct - payouts + debit_pay

    @net_amount_paid.expression
    def net_amount_paid(cls):
        payment_sum = (
            select(func.coalesce(func.sum(Payment.amount), 0))
            .where(
                Payment.invoice_uuid == cls.uuid,
                Payment.is_deleted.is_(False)
            )
            .scalar_subquery()
        )
        payouts_sum = (
            select(func.coalesce(func.sum(Payout.amount), 0))
            .select_from(InvoiceItem)
            .join(CreditNoteItem, CreditNoteItem.invoice_item_uuid == InvoiceItem.uuid)
            .join(Payout, Payout.credit_note_item_uuid == CreditNoteItem.uuid)
            .where(
                InvoiceItem.invoice_uuid == cls.uuid,
                InvoiceItem.is_deleted.is_(False),
                CreditNoteItem.is_deleted.is_(False),
                Payout.is_deleted.is_(False)
            )
            .scalar_subquery()
        )
        debit_pay_sum = (
            select(func.coalesce(func.sum(Payment.amount), 0))
            .select_from(InvoiceItem)
            .join(DebitNoteItem, DebitNoteItem.invoice_item_uuid == InvoiceItem.uuid)
            .join(Payment, Payment.debit_note_item_uuid == DebitNoteItem.uuid)
            .where(
                InvoiceItem.invoice_uuid == cls.uuid,
                InvoiceItem.is_deleted.is_(False),
                DebitNoteItem.is_deleted.is_(False),
                Payment.is_deleted.is_(False)
            )
            .scalar_subquery()
        )
        return payment_sum - payouts_sum + debit_pay_sum

    @hybrid_property
    def net_amount_due(self):
        return self.total_adjusted_amount - self.net_amount_paid

    @net_amount_due.expression
    def net_amount_due(cls):
        return cls.total_adjusted_amount - cls.net_amount_paid

    @hybrid_property
    def is_paid(self):
        # Within half a cent, not bit-exact — see MONEY_TOLERANCE. An invoice
        # settled in instalments does not land on zero: 12.30 paid as
        # 4.10 + 4.10 + 4.10 leaves 1.8e-15, so `== 0` would keep a fully-paid
        # invoice "pending" forever while the UI rounds the balance to 0.00.
        return abs(self.net_amount_due) <= MONEY_TOLERANCE

    @is_paid.expression
    def is_paid(cls):
        # kept in step with the Python branch above: the two are read
        # interchangeably (ORM attribute vs SQL filter) and must not disagree
        return func.abs(cls.net_amount_due) <= literal(MONEY_TOLERANCE)

    @hybrid_property
    def status(self):
        if self.is_deleted:
            return "void"
        if self.is_paid:
            return "paid"
        return "pending"

    @status.expression
    def status(cls):
        return case(
            [
                (cls.is_deleted, literal("void")),
                (cls.is_paid,    literal("paid")),
            ],
            else_=literal("pending")
        )

    @hybrid_property
    def is_overdue(self) -> bool:
        if self.is_paid or not self.due_date:
            return False
        due = (
            self.due_date
            if self.due_date.tzinfo is not None
            else self.due_date.replace(tzinfo=timezone.utc)
        )
        return due < datetime.now(timezone.utc)

    @is_overdue.expression
    def is_overdue(cls):
        return and_(
            cls.due_date.isnot(None),
            cls.is_paid == false(),
            cls.due_date < func.now()
        )
    def __repr__(self):
        return (
            f"<Invoice(uuid={self.uuid}, total_amount={self.total_amount}, "
            f"is_paid={self.is_paid}, paid_at={self.paid_at})>"
        )


class InvoiceItem(Base):
    __tablename__ = "invoice_item"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    invoice_uuid = Column(String(36), ForeignKey("invoice.uuid"), nullable=False)
    customer_order_item_uuid = Column(String(36), ForeignKey("customer_order_item.uuid"), nullable=False)
    price_per_unit = Column(Float, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    unit = Column(String(120), nullable=False)  # should be same as material unit
    is_deleted = Column(Boolean, default=False)

    # relations
    invoice = relationship("Invoice", back_populates="invoice_items")
    customer_order_item = relationship("CustomerOrderItem", back_populates="invoice_item")
    debit_note_items = relationship("DebitNoteItem", back_populates="invoice_item")
    credit_note_items = relationship("CreditNoteItem", back_populates="invoice_item")


    @hybrid_property
    def quantity(self):
        return self.customer_order_item.quantity

    @quantity.expression
    def quantity(cls):
        return (
            select(CustomerOrderItem.quantity)
            .where(CustomerOrderItem.uuid == cls.customer_order_item_uuid)
            .scalar_subquery()
        )

    @hybrid_property
    def total_price(self):
        return self.price_per_unit * self.quantity

    @total_price.expression
    def total_price(cls):
        return cls.price_per_unit * cls.quantity

    @hybrid_property
    def currency(self):
        return self.invoice.currency

    @currency.expression
    def currency(cls):
        return (
            select(Invoice.currency)
            .where(Invoice.uuid == cls.invoice_uuid)
            .scalar_subquery()
        )

    @hybrid_property
    def material_uuid(self):
        return self.customer_order_item.material_uuid

    @material_uuid.expression
    def material_uuid(cls):
        return (
            select(CustomerOrderItem.material_uuid)
            .where(CustomerOrderItem.uuid == cls.customer_order_item_uuid)
            .scalar_subquery()
        )

    @hybrid_property
    def material_name(self):
        return self.customer_order_item.material.name

    @material_name.expression
    def material_name(cls):
        return (
            select(Material.name)
            .join(CustomerOrderItem, CustomerOrderItem.material_uuid == Material.uuid)
            .where(CustomerOrderItem.uuid == cls.customer_order_item_uuid)
            .scalar_subquery()
        )


    def __repr__(self):
        return (
            f"<InvoiceItem(uuid={self.uuid}, material_name={self.material_name}, "
            f"quantity={self.quantity}, price_per_unit={self.price_per_unit}, total_price={self.total_price})>"
        )


class Payment(Base):
    __tablename__ = "payment"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    invoice_uuid = Column(String(36), ForeignKey("invoice.uuid"), nullable=True)
    financial_account_uuid = Column(String(36), ForeignKey("financial_account.uuid"), nullable=False)
    amount = Column(Float, nullable=False)
    currency = Column(String(120), nullable=False)
    payment_method = Column(String(120), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    notes = Column(Text, nullable=True)
    debit_note_item_uuid = Column(String(36), ForeignKey("debit_note_item.uuid"), nullable=True)
    is_deleted  = Column(Boolean, default=False)
    # trip stop where this cash was collected (set for payments taken during a trip)
    trip_stop_uuid = Column(String(36), ForeignKey("trip_stop.uuid"), nullable=True)

    # relations
    invoice = relationship("Invoice", back_populates="payments")
    financial_account = relationship("FinancialAccount", back_populates="payments")
    debit_note_item = relationship("DebitNoteItem", back_populates="payments")
    trip_stop = relationship("TripStop", backref="payments")

    @property
    def payer_name(self):
        """Who paid: the customer behind the invoice's order, or behind the debit note.

        A company name wins over a person's name, as on the payment's detail screen.
        """
        customer = None
        if self.invoice is not None and self.invoice.customer_order is not None:
            customer = self.invoice.customer_order.customer
        elif self.debit_note_item is not None:
            customer = self.debit_note_item.customer
        if customer is None:
            return None
        return customer.company_name or customer.full_name or None

    def __repr__(self):
        return (
            f"<Payment(uuid={self.uuid}, amount={self.amount}, "
            f"payment_method={self.payment_method}, created_at={self.created_at})>"
        )


# ------------------------------
# Financial & Transaction Models
# ------------------------------

class FinancialAccount(Base):
    __tablename__ = "financial_account"
    __table_args__ = (
        # At most ONE non-external account per currency per tenant: that account
        # is the default for its currency, and payment/payout resolution uses
        # one_or_none(), which would 500 on a second one. External accounts are
        # excluded on purpose — any number of those is allowed.
        Index(
            'uq_financial_account_internal_currency',
            'account_uuid', 'currency',
            unique=True,
            postgresql_where=text('is_external = false AND is_deleted = false'),
        ),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    account_name = Column(String(120), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    # balance = Column(Float, nullable=False)
    currency = Column(String(120), nullable=False)
    notes = Column(Text, nullable=True)
    is_deleted = Column(Boolean, default=False)
    is_external = Column(Boolean, default=False, nullable=False, server_default=false())

    # relations
    payments = relationship("Payment", back_populates="financial_account")
    payouts = relationship("Payout", back_populates="financial_account")
    transactions_from = relationship("Transaction", foreign_keys="Transaction.from_account_uuid", back_populates="from_account")
    transactions_to = relationship("Transaction", foreign_keys="Transaction.to_account_uuid", back_populates="to_account")

    @property
    def balance(self):
        transactions_in = sum(
            transaction.to_amount
            for transaction in self.transactions_to
            if not transaction.is_deleted
        )

        transactions_out = sum(
            transaction.from_amount
            for transaction in self.transactions_from
            if not transaction.is_deleted
        )

        payments = sum(
            payment.amount
            for payment in self.payments
            if not payment.is_deleted
        )

        payouts = sum(
            payout.amount
            for payout in self.payouts
            if not payout.is_deleted
        )

        return transactions_in - transactions_out + payments - payouts

    def __repr__(self):
        return f"<FinancialAccount(uuid={self.uuid}, account_name={self.account_name}, balance={self.balance})>"


class Transaction(Base):
    __tablename__ = "transaction"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    from_amount = Column(Float, nullable=True)
    from_currency = Column(String(120), nullable=True)
    from_account_uuid = Column(String(36), ForeignKey("financial_account.uuid"), nullable=True)
    to_account_uuid = Column(String(36), ForeignKey("financial_account.uuid"), nullable=True)
    to_amount = Column(Float, nullable=True)
    to_currency = Column(String(120), nullable=True)
    usd_to_syp_exchange_rate = Column(Float, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    notes = Column(Text, nullable=True)
    is_deleted = Column(Boolean, default=False)

    # relations
    from_account = relationship("FinancialAccount", foreign_keys=[from_account_uuid], back_populates="transactions_from")
    to_account = relationship("FinancialAccount", foreign_keys=[to_account_uuid], back_populates="transactions_to")

    def __repr__(self):
        return f"<Transaction(uuid={self.uuid}, amount={self.amount}, created_at={self.created_at})>"

# ------------------------------
# Vendor, Material & Pricing Models
# ------------------------------

class Vendor(Base):
    __tablename__ = "vendor"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    email_address = Column(String(120), nullable=True, unique=True)
    company_name = Column(String(120), nullable=False)
    full_name = Column(String(120), nullable=False)
    phone_number = Column(String(50), nullable=False)
    full_address = Column(Text, nullable=True)
    business_cards = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    category = Column(String(120), nullable=True)
    coordinates = Column(Geometry("POINT", srid=4326), nullable=True)
    is_deleted = Column(Boolean, default=False)

    # relations
    purchase_orders = relationship("PurchaseOrder", back_populates="vendor")
    expenses = relationship("Expense", back_populates="vendor")
    debit_note_items = relationship("DebitNoteItem", back_populates="vendor")
    credit_note_items = relationship("CreditNoteItem", back_populates="vendor")

    def _calculate_balance_per_currency(self, currency):
        po_total = 0
        for po in self.purchase_orders:
            if not po.is_deleted and po.currency == currency:
                po_total += po.net_amount_due

        debit_note_total = 0
        for dni in self.debit_note_items:
            if not dni.is_deleted and dni.currency == currency:
                debit_note_total += dni.amount_due

        credit_note_total = 0
        for cni in self.credit_note_items:
            if not cni.is_deleted and cni.currency == currency:
                credit_note_total += cni.amount_due
        res = credit_note_total - po_total - debit_note_total
        return res
    @property
    def balance_per_currency(self) -> dict[str, float]:
        currencies = ["USD", "SYP"]
        res = {currency: self._calculate_balance_per_currency(currency) for currency in currencies}
        return res

    def __repr__(self):
        return (
            f"<Vendor(uuid={self.uuid}, email_address={self.email_address}, "
            f"full_name={self.full_name}, category={self.category})>"
        )


class Material(Base):
    __tablename__ = "material"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    name = Column(String(120), nullable=False)
    measure_unit = Column(String(120), nullable=True)  # e.g., kg, liters, etc.
    created_at = Column(DateTime, default=datetime.utcnow)
    sku = Column(String(120), nullable=False, unique=True)
    description = Column(Text, nullable=True)
    type = Column(String(120), nullable=False)  # e.g., raw_material, product, interim
    is_deleted = Column(Boolean, default=False)

    # relations
    pricing = relationship("Pricing", back_populates="material", uselist=False)
    customer_order_items = relationship("CustomerOrderItem", back_populates="material")
    inventory = relationship("Inventory", back_populates="material")
    purchase_order_items = relationship("PurchaseOrderItem", back_populates="material")
    fixed_assets = relationship("FixedAsset", back_populates="material")
    inventory_events = relationship("InventoryEvent", back_populates="material")

    def __repr__(self):
        return f"<Material(uuid={self.uuid}, name={self.name})>"


class Pricing(Base):
    __tablename__ = "pricing"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    material_uuid = Column(String(36), ForeignKey("material.uuid"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    price_per_unit = Column(Float, nullable=False)
    currency = Column(String(120), nullable=False)
    is_deleted = Column(Boolean, default=False)

    # relations
    material = relationship("Material", back_populates="pricing")

    @property
    def unit(self):
        return self.material.measure_unit

    @property
    def material_name(self):
        return self.material.name

    @property
    def material_sku(self):
        return self.material.sku

    def __repr__(self):
        return (
            f"<Pricing(uuid={self.uuid}, material_name={self.material.name}, "
            f"price_per_unit={self.price_per_unit}, currency={self.currency})>"
        )


# ------------------------------
# Purchase & Expense Models
# ------------------------------

class PurchaseOrder(Base):
    __tablename__ = "purchase_order"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    vendor_uuid = Column(String(36), ForeignKey("vendor.uuid"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    currency = Column(String(120), nullable=False)
    is_deleted = Column(Boolean, default=False)
    notes = Column(Text, nullable=True)
    payout_due_date = Column(DateTime, nullable=True)
    vendor = relationship("Vendor", back_populates="purchase_orders")
    purchase_order_items = relationship("PurchaseOrderItem", back_populates="purchase_order")
    payouts = relationship("Payout", back_populates="purchase_order")

    @hybrid_property
    def vendor_name(self):
        return self.vendor.company_name if self.vendor else None


    @hybrid_property
    def total_amount(self):
        return sum(
            item.total_price
            for item in self.purchase_order_items
            if not item.is_deleted
        )

    @total_amount.expression
    def total_amount(cls):
        return (
            select(func.coalesce(func.sum(PurchaseOrderItem.total_price), 0))
            .where(
                PurchaseOrderItem.purchase_order_uuid == cls.uuid,
                PurchaseOrderItem.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

    @hybrid_property
    def total_adjusted_amount(self):
        return sum(
            item.adjusted_total_price
            for item in self.purchase_order_items
            if not item.is_deleted
        )

    @total_adjusted_amount.expression
    def total_adjusted_amount(cls):
        return (
            select(func.coalesce(func.sum(PurchaseOrderItem.adjusted_total_price), 0))
            .where(
                PurchaseOrderItem.purchase_order_uuid == cls.uuid,
                PurchaseOrderItem.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

    @hybrid_property
    def net_amount_paid(self):
        return sum(
            payout.amount
            for payout in self.payouts
            if not payout.is_deleted
        )

    @net_amount_paid.expression
    def net_amount_paid(cls):
        return (
            select(func.coalesce(func.sum(Payout.amount), 0))
            .where(
                Payout.purchase_order_uuid == cls.uuid,
                Payout.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

    @hybrid_property
    def net_amount_due(self):
        return self.total_adjusted_amount - self.net_amount_paid

    @net_amount_due.expression
    def net_amount_due(cls):
        return cls.total_adjusted_amount - cls.net_amount_paid

    @hybrid_property
    def is_paid(self):
        return self.net_amount_due == 0

    @is_paid.expression
    def is_paid(cls):
        return cls.net_amount_due == literal(0)

    @hybrid_property
    def status(self):
        if self.is_deleted:
            return "void"
        if self.is_paid:
            return "paid"
        return "pending"

    @status.expression
    def status(cls):
        return case(
            (cls.is_deleted, literal("void")),
            (cls.is_paid,    literal("paid")),
            else_=literal("pending")
        )

    @hybrid_property
    def is_overdue(self):
        due = (
            self.payout_due_date
            if self.payout_due_date.tzinfo is not None
            else self.payout_due_date.replace(tzinfo=timezone.utc)
        )
        return (
                not self.is_paid
                and self.payout_due_date is not None
                and due < datetime.now(timezone.utc)
        )

    @is_overdue.expression
    def is_overdue(cls):
        return and_(
            cls.payout_due_date.isnot(None),
            cls.payout_due_date < func.now(),
            cls.is_paid == literal(False)
        )

    @hybrid_property
    def is_fulfilled(self):
        return all(
            item.is_fulfilled
            for item in self.purchase_order_items
            if not item.is_deleted
        )

    @is_fulfilled.expression
    def is_fulfilled(cls):
        return ~exists(
            select(1)
            .where(
                PurchaseOrderItem.purchase_order_uuid == cls.uuid,
                PurchaseOrderItem.is_deleted.is_(False),
                PurchaseOrderItem.is_fulfilled.is_(False)
            )
        )

    @hybrid_property
    def fulfilled_at(self):
        if not self.is_fulfilled:
            return None
        times = (
            item.fulfilled_at
            for item in self.purchase_order_items
            if not item.is_deleted and item.fulfilled_at is not None
        )
        return max(times, default=None)

    @fulfilled_at.expression
    def fulfilled_at(cls):
        return (
            select(func.max(PurchaseOrderItem.fulfilled_at))
            .where(
                PurchaseOrderItem.purchase_order_uuid == cls.uuid,
                PurchaseOrderItem.is_deleted.is_(False),
                PurchaseOrderItem.fulfilled_at.isnot(None)
            )
            .scalar_subquery()
        )


class PurchaseOrderItem(Base):
    __tablename__ = "purchase_order_item"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    purchase_order_uuid = Column(String(36), ForeignKey("purchase_order.uuid"), nullable=False)
    quantity = Column(Integer, nullable=False)
    price_per_unit = Column(Float, nullable=False)
    currency = Column(String(120), nullable=False)
    unit = Column(String(120), nullable=False)  # should be same as material unit
    material_uuid = Column(String(36), ForeignKey("material.uuid"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    is_fulfilled = Column(Boolean, default=False)
    fulfilled_at = Column(DateTime, nullable=True)
    quantity_received = Column(Float, nullable=False, default=0.0)
    is_deleted = Column(Boolean, default=False)

    # relations
    purchase_order = relationship("PurchaseOrder", back_populates="purchase_order_items")
    material = relationship("Material", back_populates="purchase_order_items")
    fixed_asset = relationship("FixedAsset", back_populates="purchase_order_item", uselist=False)
    debit_note_items = relationship("DebitNoteItem", back_populates="purchase_order_item")
    credit_note_items = relationship("CreditNoteItem", back_populates="purchase_order_item")
    inventory_events = relationship("InventoryEvent", back_populates="purchase_order_item")

    @hybrid_property
    def material_name(self):
        return self.material.name

    @hybrid_property
    def total_price(self):
        return self.quantity * self.price_per_unit

    @total_price.expression
    def total_price(cls):
        return cls.quantity * cls.price_per_unit

    @hybrid_property
    def adjusted_quantity(self):
        debit_note_change = 0
        credit_note_change = 0
        # a money-only note stores inventory_change NULL; it moves no stock
        # (the SQL expression's SUM skips it the same way)
        for item in self.debit_note_items:
            if not item.is_deleted:
                debit_note_change += item.inventory_change or 0
        for item in self.credit_note_items:
            if not item.is_deleted:
                credit_note_change += item.inventory_change or 0
        return self.quantity + debit_note_change + credit_note_change

    @adjusted_quantity.expression
    def adjusted_quantity(cls):
        debit_sum = (
            select(func.coalesce(func.sum(DebitNoteItem.inventory_change), 0))
            .where(
                DebitNoteItem.purchase_order_item_uuid == cls.uuid,
                DebitNoteItem.is_deleted.is_(False)
            )
            .scalar_subquery()
        )
        credit_sum = (
            select(func.coalesce(func.sum(CreditNoteItem.inventory_change), 0))
            .where(
                CreditNoteItem.purchase_order_item_uuid == cls.uuid,
                CreditNoteItem.is_deleted.is_(False)
            )
            .scalar_subquery()
        )
        return cls.quantity + debit_sum + credit_sum

    @hybrid_property
    def adjusted_total_price(self):
        total_debit_note_price = 0
        total_credit_note_price = 0
        for item in self.debit_note_items:
            if not item.is_deleted:
                total_debit_note_price += item.amount
        for item in self.credit_note_items:
            if not item.is_deleted:
                total_credit_note_price += item.amount
        return self.total_price + total_debit_note_price - total_credit_note_price

    @adjusted_total_price.expression
    def adjusted_total_price(cls):
        debit_price_sum = (
            select(func.coalesce(func.sum(DebitNoteItem.amount), 0))
            .where(
                DebitNoteItem.purchase_order_item_uuid == cls.uuid,
                DebitNoteItem.is_deleted.is_(False)
            )
            .scalar_subquery()
        )
        credit_price_sum = (
            select(func.coalesce(func.sum(CreditNoteItem.amount), 0))
            .where(
                CreditNoteItem.purchase_order_item_uuid == cls.uuid,
                CreditNoteItem.is_deleted.is_(False)
            )
            .scalar_subquery()
        )
        return cls.total_price + debit_price_sum - credit_price_sum

    @hybrid_property
    def adjusted_price_per_unit(self):
        if self.adjusted_quantity == 0:
            return 0
        return self.adjusted_total_price / self.adjusted_quantity

    @adjusted_price_per_unit.expression
    def adjusted_price_per_unit(cls):
        return case(
            (cls.adjusted_quantity == 0, literal(0)),
            else_=cls.adjusted_total_price / cls.adjusted_quantity
        )
    def __repr__(self):
        return (
            f"<PurchaseOrderItem(uuid={self.uuid}, material_name={self.material.name}, "
            f"quantity={self.quantity}, price_per_unit={self.price_per_unit}, total_price={self.total_price})>"
        )


class Payout(Base):
    __tablename__ = "payout"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    purchase_order_uuid = Column(String(36), ForeignKey("purchase_order.uuid"), nullable=True)
    expense_uuid = Column(String(36), ForeignKey("expense.uuid"), nullable=True)
    amount = Column(Float, nullable=False)
    currency = Column(String(120), nullable=False)
    financial_account_uuid = Column(String(36), ForeignKey("financial_account.uuid"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    notes = Column(Text, nullable=True)
    employee_uuid = Column(String(36), ForeignKey("employee.uuid"), nullable=True)
    credit_note_item_uuid = Column(String(36), ForeignKey("credit_note_item.uuid"), nullable=True)
    is_deleted = Column(Boolean, default=False)

    # relations
    financial_account = relationship("FinancialAccount", back_populates="payouts")
    purchase_order = relationship("PurchaseOrder", back_populates="payouts")
    expense = relationship("Expense", back_populates="payouts")
    employee = relationship("Employee", back_populates="payouts")
    credit_note_item = relationship("CreditNoteItem", back_populates="payouts")

    @property
    def paid_for(self):
        """What this payout paid for, in words: the expense, the PO's vendor, the
        employee, or the credit note's customer."""
        if self.expense is not None:
            return self.expense.description or self.expense.category
        if self.purchase_order is not None and self.purchase_order.vendor is not None:
            return self.purchase_order.vendor.company_name
        if self.employee is not None:
            return self.employee.full_name
        if self.credit_note_item is not None and self.credit_note_item.customer is not None:
            customer = self.credit_note_item.customer
            return customer.company_name or customer.full_name
        return None

    def __repr__(self):
        return f"<Payout(uuid={self.uuid}, amount={self.amount}, currency={self.currency})>"


class Expense(Base):
    __tablename__ = "expense"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    amount = Column(Float, nullable=False)
    currency = Column(String(120), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    vendor_uuid = Column(String(36), ForeignKey("vendor.uuid"), nullable=True)
    # set when the cost belongs to a particular run (fuel, tolls, a driver's
    # meal); null for the ordinary overheads that are not trip-specific
    trip_uuid = Column(String(36), ForeignKey("trip.uuid"), nullable=True, index=True)
    # the vehicle the cost belongs to. May be set directly (a standalone
    # vehicle expense), but for a trip expense it is derived from the trip's
    # assigned vehicle, never the two disagreeing.
    vehicle_uuid = Column(String(36), ForeignKey("vehicle.uuid"), nullable=True, index=True)
    category = Column(String(120), nullable=False)  # e.g., salary, etc.
    is_deleted = Column(Boolean, default=False)
    description = Column(Text, nullable=True)
    # status = Column(String(120), nullable=False)  # e.g., void, pending, paid, etc.


    # relations
    vendor = relationship("Vendor", back_populates="expenses")
    trip = relationship("Trip", back_populates="expenses")
    payouts = relationship("Payout", back_populates="expense")

    @hybrid_property
    def amount_paid(self):
        return sum(
            payout.amount
            for payout in self.payouts
            if not payout.is_deleted
        )

    @amount_paid.expression
    def amount_paid(cls):
        return (
            select(func.coalesce(func.sum(Payout.amount), 0))
            .where(
                Payout.expense_uuid == cls.uuid,
                Payout.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

    @hybrid_property
    def amount_due(self):
        return self.amount - self.amount_paid

    @amount_due.expression
    def amount_due(cls):
        return cls.amount - cls.amount_paid

    @hybrid_property
    def is_paid(self):
        return self.amount_due == 0

    @is_paid.expression
    def is_paid(cls):
        return cls.amount_due == literal(0)

    @hybrid_property
    def status(self):
        if self.is_deleted:
            return "void"
        if self.is_paid:
            return "paid"
        return "pending"

    @status.expression
    def status(cls):
        # void if deleted, paid if zero due, else pending
        return case(
            (cls.is_deleted, literal("void")),
            (cls.is_paid,    literal("paid")),
            else_=literal("pending")
        )

    @hybrid_property
    def paid_at(self):
        if not self.is_paid:
            return None
        times = (
            payout.created_at
            for payout in self.payouts
            if not payout.is_deleted
        )
        return max(times, default=None)
    @paid_at.expression
    def paid_at(cls):
        return (
            select(func.max(Payout.created_at))
            .where(
                Payout.expense_uuid == cls.uuid,
                Payout.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

class Employee(Base):
    __tablename__ = "employee"
    __table_args__ = (
        # A card identifies one live employee within a company. Deleted employees
        # are excluded so their card can be handed to someone else.
        Index(
            "uq_employee_account_rfid_code",
            "account_uuid", "rfid_code",
            unique=True,
            postgresql_where=text("rfid_code IS NOT NULL AND is_deleted = false"),
        ),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    email_address = Column(String(120), nullable=True, unique=True)
    full_name = Column(String(120), nullable=False)
    phone_number = Column(String(50), nullable=False)
    full_address = Column(Text, nullable=True)
    identification = Column(Text, nullable=True)  # URL(s) or file path(s)
    notes = Column(Text, nullable=True)
    role = Column(String(120), nullable=True)
    is_deleted = Column(Boolean, default=False)
    image = Column(Text, nullable=True)  # URL(s) or file path(s)
    # Attendance card, typed in by a USB RFID reader. Not a login credential:
    # user.rfid_token is the one that signs a user in.
    rfid_code = Column(String(128), nullable=True)

    # relations
    payouts = relationship("Payout", back_populates="employee")


class AttendanceEvent(Base):
    """One attendance entry: a card scan at the kiosk, or an admin's manual entry.

    A row's facts are never edited. An admin corrects attendance by adding a manual
    row or by voiding a wrong one; a voided row stays, with who voided it and why,
    and is left out of the in/out rule, the kiosk list and analytics."""
    __tablename__ = "attendance_event"
    __table_args__ = (
        Index("ix_attendance_event_account_day", "account_uuid", "business_day"),
        Index("ix_attendance_event_account_employee_scanned",
              "account_uuid", "employee_uuid", "scanned_at"),
        CheckConstraint("direction IN ('in', 'out')", name="ck_attendance_event_direction"),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False)
    employee_uuid = Column(String(36), ForeignKey('employee.uuid'), nullable=False)
    # server clock, naive UTC like every other timestamp
    scanned_at = Column(DateTime, nullable=False)
    # Damascus calendar day of scanned_at (see billing_cycle.damascus_date)
    business_day = Column(Date, nullable=False)
    direction = Column(String(8), nullable=False)
    source = Column(String(16), nullable=False)
    # the code as scanned, kept for audit even if the employee's card changes
    rfid_code = Column(String(128), nullable=True)
    recorded_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    # why an admin added a manual entry
    note = Column(Text, nullable=True)
    voided_at = Column(DateTime, nullable=True)
    voided_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    void_reason = Column(Text, nullable=True)

    employee = relationship("Employee")


class AttendancePolicy(Base):
    """A company's working hours, used to judge lateness and absence."""
    __tablename__ = "attendance_policy"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, unique=True)
    # Damascus wall-clock times
    work_start = Column(Time, nullable=False)
    work_end = Column(Time, nullable=False)
    late_grace_minutes = Column(Integer, nullable=False)
    # Python weekday numbers (Monday = 0 ... Sunday = 6)
    weekend_days = Column(ARRAY(Integer), nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    updated_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)


# ------------------------------
# Fixed Assets, Batch, Inventory, Warehouse & Related Events
# ------------------------------

class FixedAsset(Base):
    __tablename__ = "fixed_asset"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    name = Column(String(120), nullable=False)
    description = Column(Text, nullable=True)
    purchase_date = Column(DateTime, nullable=False,default=datetime.utcnow)
    annual_depreciation_rate = Column(Float, nullable=False)  # in percentage
    purchase_order_item_uuid = Column(String(36), ForeignKey("purchase_order_item.uuid"), nullable=True)
    is_deleted = Column(Boolean, default=False)
    # Optional: an asset entered by hand (a building, office furniture) need not be a
    # catalogued material or come from a purchase order.
    material_uuid = Column(String(36), ForeignKey("material.uuid"), nullable=True)
    quantity = Column(Float, nullable=False)
    price_per_unit = Column(Float, nullable=False)
    # USD or SYP. Copied from the purchase order item when the asset comes from one.
    currency = Column(String(120), nullable=False)

    # relations
    purchase_order_item = relationship("PurchaseOrderItem", back_populates="fixed_asset")
    material = relationship("Material", back_populates="fixed_assets")

    @property
    def current_value(self):
        # Calculate the current value based on the purchase date and annual depreciation rate
        years = (datetime.utcnow() - self.purchase_date).days / 365.25
        depreciation = (self.annual_depreciation_rate / 100) * years
        # Straight-line depreciation runs past zero once years * rate > 100%;
        # a fully depreciated asset is worth nothing, never a negative amount.
        return max(0.0, (self.price_per_unit * self.quantity) * (1 - depreciation))

    def __repr__(self):
        return (
            f"<FixedAsset(uuid={self.uuid}, name={self.name}, current_value={self.current_value}, "
            f"annual_depreciation_rate={self.annual_depreciation_rate})>"
        )

    @property
    def unit(self):
        # No material, or a material without a measure unit, means no unit.
        return self.material.measure_unit if self.material else None
    @property
    def total_price(self):
        return self.price_per_unit * self.quantity


class ProcessTemplate(Base):
    """Named, reusable pre-fill for the process create form (type, notes,
    inputs/outputs). Pure convenience data — no FK side effects."""
    __tablename__ = "process_template"
    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    name = Column(String(255), nullable=False)
    type = Column(String(120), nullable=False)
    notes = Column(Text, nullable=True)
    data = Column(MutableDict.as_mutable(JSONB), default=dict)
    is_deleted = Column(Boolean, default=False, nullable=False, server_default=false())


class Process(Base):
    __tablename__ = "process"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    type = Column(String(120), nullable=False)  # e.g., powder_preparation, coated_peanuts
    notes = Column(Text, nullable=True)
    is_deleted = Column(Boolean, default=False)
    data = Column(MutableDict.as_mutable(JSONB), default=dict)
    workflow_execution_uuid = Column(String(36), ForeignKey("workflow_execution.uuid"), nullable=True)
    # "estimated" until the real output is measured, then "final". A lot's cost is
    # ingredients / output, so an estimate left alone keeps the wrong unit cost.
    output_status = Column(String(20), nullable=False, default="final", server_default="final")
    # the outputs as first estimated, kept after they are corrected
    estimated_outputs = Column(JSONB, nullable=True)
    # one entry per change: {action, at, by_uuid, by_name, outputs}
    output_history = Column(JSONB, nullable=True)
    finalized_at = Column(DateTime, nullable=True)
    finalized_by_uuid = Column(String(36), ForeignKey('user.uuid', name="fk_process_finalized_by_uuid"), nullable=True)

    # relations
    inventory_events = relationship("InventoryEvent", back_populates="process")
    workflow_execution = relationship("WorkflowExecution", back_populates="processes")
    quality_control = relationship("QualityControl", back_populates="process", uselist=False)



class Warehouse(Base):
    __tablename__ = "warehouse"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    name = Column(String(120), nullable=False, unique=True)
    address = Column(Text, nullable=False)
    coordinates = Column(Geometry("POINT", srid=4326), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    notes = Column(Text, nullable=True)
    is_deleted = Column(Boolean, default=False)

    # relations
    inventories = relationship("Inventory", back_populates="warehouse")

    def __repr__(self):
        return f"<Warehouse(uuid={self.uuid}, name={self.name}, location={self.location})>"


class Inventory(Base):
    __tablename__ = "inventory"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    material_uuid = Column(String(36), ForeignKey("material.uuid"))
    warehouse_uuid = Column(String(36), ForeignKey("warehouse.uuid"), nullable=False)
    notes = Column(Text, nullable=True)
    is_deleted = Column(Boolean, default=False)
    lot_id = Column(String(120), nullable=False, unique=True)
    expiration_date = Column(DateTime, nullable=True)  # for perishable items
    _cached_cost_per_unit = Column(Float, nullable=True)
    unit = Column(String(120), nullable=False)  # should be same as material unit
    _cached_current_quantity = Column(Float, nullable=True) # only for caching
    _cached_original_quantity = Column(Float, nullable=True) # only for caching
    is_active = Column(Boolean, default=True)
    currency = Column(String(120), nullable=True)

    # relations
    material = relationship("Material", back_populates="inventory")
    warehouse = relationship("Warehouse", back_populates="inventories")
    inventory_events = relationship("InventoryEvent", back_populates="inventory")
    created_by = relationship("User", foreign_keys=[created_by_uuid])

    @property
    def created_by_name(self):
        """The creator's display name, for screens that would otherwise show a raw id."""
        u = self.created_by
        return f"{u.first_name} {u.last_name}".strip() if u else None

    @hybrid_property
    def original_quantity(self):
        events = [event for event in self.inventory_events if not event.is_deleted]
        if events:
            return sum([event.quantity for event in events if event.affect_original])
        return 0

    @original_quantity.expression
    def original_quantity(cls):
        IE = aliased(InventoryEvent)
        return (
            select(func.coalesce(func.sum(IE.quantity), 0))
            .where(
                IE.inventory_uuid == cls.uuid,
                IE.is_deleted       == False,
                IE.affect_original  == True,
                )
            .scalar_subquery()
        )


    @hybrid_property
    def current_quantity(self):
        events = [event for event in self.inventory_events if not event.is_deleted]
        if events:
            return self.original_quantity + sum([event.quantity for event in events if not event.affect_original])
        return 0

    @current_quantity.expression
    def current_quantity(cls):
        IE = aliased(InventoryEvent)
        return (
            select(func.coalesce(func.sum(IE.quantity), 0))
            .where(
                IE.inventory_uuid == cls.uuid,
                IE.is_deleted      == False,
                )
            .scalar_subquery()
        )

    def __repr__(self):
        return (
            f"<Inventory(uuid={self.uuid}, material_name={self.material.name}, "
            f"current_quantity={self.current_quantity}, unit={self.unit})>"
        )


class InventoryEvent(Base):
    __tablename__ = "inventory_event"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    inventory_uuid = Column(String(36), ForeignKey("inventory.uuid"), nullable=False)
    purchase_order_item_uuid = Column(String(36), ForeignKey("purchase_order_item.uuid"), nullable=True)
    process_uuid = Column(String(36), ForeignKey("process.uuid"), nullable=True)
    customer_order_item_uuid = Column(String(36), ForeignKey("customer_order_item.uuid"), nullable=True)
    event_type = Column(String(120), nullable=False)  # e.g., addition, removal, adjustment, transfer, etc.
    quantity = Column(Float, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    notes = Column(Text, nullable=True)
    debit_note_item_uuid = Column(String(36), ForeignKey("debit_note_item.uuid"), nullable=True)
    credit_note_item_uuid = Column(String(36), ForeignKey("credit_note_item.uuid"), nullable=True)
    material_uuid = Column(String(36), ForeignKey("material.uuid"), nullable=False)
    is_deleted = Column(Boolean, default=False)
    cost_per_unit = Column(Float, nullable=True)
    currency = Column(String(120), nullable=True)
    affect_original = Column(Boolean, default=False)  # whether to affect the original quantity or not
    # why stock was lost or found (StockReason); only counts and write-offs set it
    reason = Column(String(40), nullable=True)
    stock_count_line_uuid = Column(
        String(36), ForeignKey("stock_count_line.uuid", name="fk_inventory_event_stock_count_line_uuid"),
        nullable=True, index=True)

    # relations
    inventory = relationship("Inventory", back_populates="inventory_events")
    purchase_order_item = relationship("PurchaseOrderItem", back_populates="inventory_events")
    process = relationship("Process", back_populates="inventory_events")
    customer_order_item = relationship("CustomerOrderItem", back_populates="inventory_events")
    debit_note_item = relationship("DebitNoteItem", back_populates="inventory_events")
    credit_note_item = relationship("CreditNoteItem", back_populates="inventory_events")
    material = relationship("Material", back_populates="inventory_events")
    stock_count_line = relationship("StockCountLine")

    def __repr__(self):
        return (
            f"<InventoryEvent(uuid={self.uuid}, inventory_uuid={self.inventory_uuid}, "
            f"event_type={self.event_type}, quantity={self.quantity})>"
        )


class StockCount(Base):
    """One physical count: open while people enter quantities, then posted."""
    __tablename__ = "stock_count"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid', name="fk_stock_count_account_uuid"),
                          nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid', name="fk_stock_count_created_by_uuid"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    warehouse_uuid = Column(String(36), ForeignKey("warehouse.uuid", name="fk_stock_count_warehouse_uuid"),
                            nullable=False)
    status = Column(String(20), nullable=False, default="open")  # open, posted, reversed, cancelled
    notes = Column(Text, nullable=True)
    posted_at = Column(DateTime, nullable=True)
    posted_by_uuid = Column(String(36), ForeignKey('user.uuid', name="fk_stock_count_posted_by_uuid"), nullable=True)
    reversed_at = Column(DateTime, nullable=True)
    reversed_by_uuid = Column(String(36), ForeignKey('user.uuid', name="fk_stock_count_reversed_by_uuid"), nullable=True)
    is_deleted = Column(Boolean, default=False, nullable=False)

    warehouse = relationship("Warehouse")
    created_by = relationship("User", foreign_keys=[created_by_uuid])
    posted_by = relationship("User", foreign_keys=[posted_by_uuid])
    lines = relationship("StockCountLine", back_populates="stock_count")


class StockCountLine(Base):
    """One material in a count. What the books said is captured when the
    quantity is entered, so sales made after the count do not look like a loss."""
    __tablename__ = "stock_count_line"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid', name="fk_stock_count_line_account_uuid"),
                          nullable=False, index=True)
    stock_count_uuid = Column(String(36), ForeignKey("stock_count.uuid", name="fk_stock_count_line_stock_count_uuid"),
                              nullable=False, index=True)
    material_uuid = Column(String(36), ForeignKey("material.uuid", name="fk_stock_count_line_material_uuid"),
                           nullable=False, index=True)
    counted_quantity = Column(Float, nullable=True)  # null = not counted; zero has to be typed
    counted_at = Column(DateTime, nullable=True)
    counted_by_uuid = Column(String(36), ForeignKey('user.uuid', name="fk_stock_count_line_counted_by_uuid"),
                             nullable=True)
    system_quantity = Column(Float, nullable=True)  # books at counted_at, every lot
    # no longer written: counts ignore vans since 2027-01-02. Kept for the ones posted before.
    vehicle_quantity = Column(Float, nullable=True)
    vehicle_negative = Column(Boolean, nullable=False, default=False)
    is_skipped = Column(Boolean, nullable=False, default=False)
    reason = Column(String(40), nullable=True)
    notes = Column(Text, nullable=True)
    # typed when stock is found and no lot of the material has a known cost
    cost_per_unit = Column(Float, nullable=True)
    currency = Column(String(120), nullable=True)

    stock_count = relationship("StockCount", back_populates="lines")
    material = relationship("Material")

    __table_args__ = (
        UniqueConstraint("stock_count_uuid", "material_uuid", name="uq_stock_count_line_count_material"),
    )


# ------------------------------
# Debit & Credit Note Models
# ------------------------------

class DebitNoteItem(Base):
    __tablename__ = "debit_note_item"
    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)

    amount = Column(Float, nullable=False)
    currency = Column(String(120), nullable=False)
    notes = Column(Text, nullable=True)
    # status = Column(String(120), nullable=False)  # e.g., void, pending, paid
    # paid_at = Column(DateTime, nullable=True)
    invoice_item_uuid = Column(String(36), ForeignKey("invoice_item.uuid"), nullable=True)
    customer_order_item_uuid = Column(String(36), ForeignKey("customer_order_item.uuid"), nullable=True)
    customer_uuid = Column(String(36), ForeignKey("customer.uuid"), nullable=True)
    vendor_uuid = Column(String(36), ForeignKey("vendor.uuid"), nullable=True)
    purchase_order_item_uuid = Column(String(36), ForeignKey("purchase_order_item.uuid"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    is_deleted = Column(Boolean, default=False)
    inventory_change = Column(Float, nullable=True)  # positive or negative change in inventory

    # relations
    invoice_item = relationship("InvoiceItem", back_populates="debit_note_items")
    customer_order_item = relationship("CustomerOrderItem", back_populates="debit_note_items")
    purchase_order_item = relationship("PurchaseOrderItem", back_populates="debit_note_items")
    customer = relationship("Customer", back_populates="debit_note_items")
    vendor = relationship("Vendor", back_populates="debit_note_items")
    inventory_events = relationship("InventoryEvent", back_populates="debit_note_item")
    payments = relationship("Payment", back_populates="debit_note_item")

    @validates('amount')
    def _validate_amount(self, key, value):
        if value is None or value <= 0:
            raise ValueError(f"'{key}' must be positive, got {value!r}")
        return value


    @hybrid_property
    def amount_paid(self):
        return sum(
            p.amount for p in self.payments if not p.is_deleted
        )

    @amount_paid.expression
    def amount_paid(cls):
        return (
            select(func.coalesce(func.sum(Payment.amount), 0))
            .where(
                Payment.debit_note_item_uuid == cls.uuid,
                Payment.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

    @hybrid_property
    def amount_due(self):
        return self.amount - self.amount_paid

    @amount_due.expression
    def amount_due(cls):
        return cls.amount - cls.amount_paid

    @hybrid_property
    def status(self):
        if self.is_deleted:
            return "void"
        if self.amount_due == 0:
            return "paid"
        return "pending"

    @status.expression
    def status(cls):
        return case(
            (cls.is_deleted, literal("void")),
            (cls.amount_due == 0, literal("paid")),
            else_=literal("pending")
        )

    @hybrid_property
    def paid_at(self):
        if self.amount_due != 0:
            return None
        payments = [p.created_at for p in self.payments if not p.is_deleted]
        return max(payments, default=None)

    @paid_at.expression
    def paid_at(cls):
        paid_subq = (
            select(func.max(Payment.created_at))
            .where(
                Payment.debit_note_item_uuid == cls.uuid,
                Payment.is_deleted.is_(False)
            )
            .scalar_subquery()
        )
        return case(
            (cls.amount_due == 0, paid_subq),
            else_=literal(None)
        )

    @hybrid_property
    def is_paid(self):
        # paired with the tolerant guard in PaymentDomain.create_payment: if the
        # payment that settles this is accepted, the item has to read as settled
        return abs(self.amount_due) <= MONEY_TOLERANCE

    @is_paid.expression
    def is_paid(cls):
        return func.abs(cls.amount_due) <= literal(MONEY_TOLERANCE)

    def __repr__(self):
        return f"<DebitNoteItem(uuid={self.uuid}, amount={self.amount}, status={self.status})>"


class CreditNoteItem(Base):
    __tablename__ = "credit_note_item"
    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    amount = Column(Float, nullable=False)
    currency = Column(String(120), nullable=False)
    notes = Column(Text, nullable=True)
    invoice_item_uuid = Column(String(36), ForeignKey("invoice_item.uuid"), nullable=True)
    customer_order_item_uuid = Column(String(36), ForeignKey("customer_order_item.uuid"), nullable=True)
    customer_uuid = Column(String(36), ForeignKey("customer.uuid"), nullable=True)
    vendor_uuid = Column(String(36), ForeignKey("vendor.uuid"), nullable=True)
    purchase_order_item_uuid = Column(String(36), ForeignKey("purchase_order_item.uuid"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    is_deleted = Column(Boolean, default=False)
    inventory_change = Column(Float, nullable=True)  # positive or negative change in inventory

    # relations
    invoice_item = relationship("InvoiceItem", back_populates="credit_note_items")
    customer_order_item = relationship("CustomerOrderItem", back_populates="credit_note_items")
    purchase_order_item = relationship("PurchaseOrderItem", back_populates="credit_note_items")
    inventory_events = relationship("InventoryEvent", back_populates="credit_note_item")
    customer = relationship("Customer", back_populates="credit_note_items")
    vendor = relationship("Vendor", back_populates="credit_note_items")
    payouts = relationship("Payout", back_populates="credit_note_item")

    @validates('amount')
    def _validate_amount(self, key, value):
        if value is None or value <= 0:
            raise ValueError(f"'{key}' must be positive, got {value!r}")
        return value


    @hybrid_property
    def amount_paid(self):
        return sum(
            p.amount for p in self.payouts if not p.is_deleted
        )

    @amount_paid.expression
    def amount_paid(cls):
        # filters PAYOUT rows, matching the Python branch above — this said
        # Payment.is_deleted for a while (copy-paste from the debit twin),
        # which cross-joined the unrelated payment table into the subquery
        return (
            select(func.coalesce(func.sum(Payout.amount), 0))
            .where(
                Payout.credit_note_item_uuid == cls.uuid,
                Payout.is_deleted.is_(False)
            )
            .scalar_subquery()
        )

    @hybrid_property
    def amount_due(self):
        return self.amount - self.amount_paid

    @amount_due.expression
    def amount_due(cls):
        return cls.amount - cls.amount_paid

    @hybrid_property
    def status(self):
        if self.is_deleted:
            return "void"
        if self.amount_due == 0:
            return "paid"
        return "pending"

    @status.expression
    def status(cls):
        return case(
            (cls.is_deleted, literal("void")),
            (cls.amount_due == 0, literal("paid")),
            else_=literal("pending")
        )

    @hybrid_property
    def paid_at(self):
        if self.amount_due != 0:
            return None
        payouts = [p.created_at for p in self.payouts if not p.is_deleted]
        return max(payouts, default=None)

    @paid_at.expression
    def paid_at(cls):
        paid_subq = (
            select(func.max(Payout.created_at))
            .where(
                Payout.credit_note_item_uuid == cls.uuid,
                Payout.is_deleted.is_(False)
            )
            .scalar_subquery()
        )
        return case(
            (cls.amount_due == 0, paid_subq),
            else_=literal(None)
        )

    @hybrid_property
    def is_paid(self):
        return self.amount_due == 0
    @is_paid.expression
    def is_paid(cls):
        return cls.amount_due == literal(0)

class Workflow(Base):
    __tablename__ = "workflow"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    # platform-global definition — deliberately NOT tenant-scoped: every
    # account shares the same workflow/task definitions (superuser-managed)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    name = Column(String(120), nullable=False, unique=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    description = Column(Text, nullable=True)
    tags = Column(ARRAY(String), nullable=True,default=list)
    is_deleted = Column(Boolean, default=False)
    parameters = Column(MutableDict.as_mutable(JSONB), default=dict)
    callback_fns = Column(ARRAY(String), nullable=True,default=list)

    # relations
    tasks = relationship("Task", back_populates="workflow")
    workflow_executions = relationship("WorkflowExecution", back_populates="workflow")


class Task(Base):
    __tablename__ = "task"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    # Definition rows (workflow_uuid set) are platform-global and deliberately
    # NOT tenant-scoped. Dynamic rows (workflow_uuid NULL, minted per trip
    # stop) carry customer PII and ARE tenant data: TaskRepository derives
    # their tenancy through task_execution.account_uuid — do not query this
    # table around the repository in request scope.
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    workflow_uuid = Column(String(36), ForeignKey("workflow.uuid"), nullable=True)
    parent_task_uuid = Column(String(36), ForeignKey("task.uuid"), nullable=True)  # Self-referencing foreign key
    name = Column(String(120), nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    operator = Column(String(120), nullable=False)
    task_inputs = Column(MutableDict.as_mutable(JSONB), default=dict)
    depends_on = Column(ARRAY(String), nullable=True, default=[])  # List of task names this task depends on
    callback_fns = Column(ARRAY(String), nullable=True, default=list)
    is_deleted = Column(Boolean, default=False)

    # Relations
    workflow = relationship("Workflow", back_populates="tasks")
    parent_task = relationship("Task", remote_side=[uuid])  # Remove backref here
    child_tasks = relationship("Task", back_populates="parent_task")  # Automatically creates the reverse relationship
    task_executions = relationship("TaskExecution", back_populates="task")

class WorkflowExecution(Base):
    __tablename__ = "workflow_execution"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    is_deleted = Column(Boolean, nullable=False, default=False, server_default=false())
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    workflow_uuid = Column(String(36), ForeignKey("workflow.uuid"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    status = Column(String(120), nullable=False)  # e.g. in_progress, completed, failed
    result = Column(MutableDict.as_mutable(JSONB), default=dict)
    parameters = Column(MutableDict.as_mutable(JSONB), default=dict)
    error_message = Column(Text, nullable=True)
    start_time = Column(DateTime, nullable=True)
    end_time = Column(DateTime, nullable=True)
    # relations
    workflow = relationship("Workflow", back_populates="workflow_executions")
    task_executions = relationship("TaskExecution", back_populates="workflow_execution")
    processes = relationship("Process", back_populates="workflow_execution")
    trips = relationship("Trip", back_populates="workflow_execution")

    @hybrid_property
    def name(self):
        return self.workflow.name if self.workflow else None

    @name.expression
    def name(cls):
        return select(Workflow.name).where(Workflow.uuid == cls.workflow_uuid).scalar_subquery()

    @hybrid_property
    def tags(self):
        return self.workflow.tags if self.workflow else []

    @tags.expression
    def tags(cls):
        # build the scalar subquery…
        sq = (
            select(Workflow.tags)
            .where(Workflow.uuid == cls.workflow_uuid)
            .scalar_subquery()
        )
        # then cast it explicitly to Postgres ARRAY(String)
        return cast(sq, ARRAY(String))

    @hybrid_property
    def callback_fns(self):
        return self.workflow.callback_fns if self.workflow else []

class TaskExecution(Base):
    __tablename__ = "task_execution"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    completed_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    task_uuid = Column(String(36), ForeignKey("task.uuid"), nullable=True) # nullable for child tasks
    parent_task_execution_uuid = Column(String(36), ForeignKey("task_execution.uuid"), nullable=True)  # Parent TaskExecution if this is a child task
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    status = Column(String(120), nullable=False)  # e.g., in_progress, completed, failed
    result = Column(MutableDict.as_mutable(JSONB), default=dict)
    error_message = Column(Text, nullable=True)
    start_time = Column(DateTime, nullable=True)
    end_time = Column(DateTime, nullable=True)
    depends_on = Column(ARRAY(String), nullable=True, default=[])  # List of task_execution_uuids this execution depends on
    workflow_execution_uuid = Column(String(36), ForeignKey("workflow_execution.uuid"), nullable=False)

    # Relations
    task = relationship("Task", back_populates="task_executions")
    workflow_execution = relationship("WorkflowExecution", back_populates="task_executions")
    parent_task_execution = relationship("TaskExecution", remote_side=[uuid], back_populates="child_task_executions")
    child_task_executions = relationship("TaskExecution", back_populates="parent_task_execution")  # Reverse relationship for child task executions

    @hybrid_property
    def name(self):
        return self.task.name if self.task else None

    @name.expression
    def name(cls):
        return select(Task.name).where(Task.uuid == cls.task_uuid).scalar_subquery()

    @hybrid_property
    def callback_fns(self):
        return self.task.callback_fns if self.task else []

    @hybrid_property
    def operator(self):
        return self.task.operator

    @hybrid_property
    def task_inputs(self):
        return self.task.task_inputs if self.task else {}



class QualityControl(Base):
    __tablename__ = "quality_control"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    data = Column(MutableDict.as_mutable(JSONB), default=dict, nullable=True)
    notes = Column(Text, nullable=True)
    process_uuid = Column(String(36), ForeignKey("process.uuid"), nullable=False)
    type = Column(String(120), nullable=False)  # e.g., quality_check, inspection

    # relations
    process = relationship("Process", back_populates="quality_control")


class Vehicle(Base):
    __tablename__ = "vehicle"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    plate_number = Column(String(120), nullable=False, unique=True)
    model = Column(String(120), nullable=False)
    make = Column(String(120), nullable=False)
    year = Column(Integer, nullable=False)
    color = Column(String(120), nullable=False)
    notes = Column(Text, nullable=True)
    is_deleted = Column(Boolean, default=False)
    vin = Column(String(120), nullable=True, unique=True)
    status = Column(String(120), nullable=False)

    # relations
    trips = relationship("Trip", back_populates="vehicle")
    created_by = relationship("User", foreign_keys=[created_by_uuid])

    @property
    def created_by_name(self):
        """The creator's display name, for screens that would otherwise show a raw id."""
        u = self.created_by
        return f"{u.first_name} {u.last_name}".strip() if u else None



class ServiceArea(Base):
    __tablename__ = "service_area"
    # Unique per company, deleted rows included: trips and workflow results
    # store area NAMES and the router resolves them without an is_deleted
    # filter, so a reused name would merge two shapes into one route.
    __table_args__ = (
        UniqueConstraint('account_uuid', 'name', name='uq_service_area_account_uuid_name'),
    )
    uuid        = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    name        = Column(String(120), nullable=False)
    description = Column(Text, nullable=True)
    geometry        = Column(Geometry("POLYGON", srid=4326), nullable=False)
    is_deleted  = Column(Boolean, default=False)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

class RoutingStrategy(Base):
    """A saved priority-routing recipe for trip setup (2026-08 revamp).

    `config` holds the ordered priorities, each with its filters (tags,
    category, debt, last-effective-stop age) and an optional per-priority
    stop cap — shape validated by app/dto/routing_strategy.RoutingStrategyConfig.
    The strategy is offered by NAME in the setup form's dropdown next to the
    built-in 'manual', and looked up case-insensitively when the route step
    runs. Tenant-scoped: each account curates its own strategies.
    """
    __tablename__ = "routing_strategy"
    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    name = Column(String(64), nullable=False)
    config = Column(JSONB, nullable=False)
    is_deleted = Column(Boolean, nullable=False, default=False, server_default=false())


class Trip(Base):
    __tablename__ = "trip"
    uuid        = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    is_deleted = Column(Boolean, nullable=False, default=False, server_default=false())
    vehicle_uuid = Column(String(36), ForeignKey("vehicle.uuid"), nullable=False)
    # optional short label for the run, set on the start-trip form and
    # defaulted to the start date; null on every trip that predates it
    name = Column(String(120), nullable=True)
    distribution_area = Column(Geometry("POLYGON", srid=4326), nullable=True)  # Area covered by the trip
    notes = Column(Text, nullable=True)
    status = Column(String(120), nullable=False)  # e.g., planned, in_progress, completed, cancelled
    start_warehouse_uuid = Column(String(36), ForeignKey("warehouse.uuid"), nullable=True)
    end_warehouse_uuid = Column(String(36), ForeignKey("warehouse.uuid"), nullable=True)
    start_time = Column(DateTime, nullable=True)
    end_time = Column(DateTime, nullable=True)
    start_point = Column(Geometry("POINT", srid=4326), nullable=True)  # Starting point of the trip
    end_point = Column(Geometry("POINT", srid=4326), nullable=True)  # Ending point of the trip
    data = Column(MutableDict.as_mutable(JSONB), default=dict, nullable=True)
    workflow_execution_uuid = Column(String(36), ForeignKey("workflow_execution.uuid"), nullable=True)
    service_area_names = Column(ARRAY(String), nullable=True, default=list)
    # snapshots of the vehicle's per-material inventory at trip start / end ({material_uuid: qty})
    start_inventory = Column(MutableDict.as_mutable(JSONB), nullable=True)
    end_inventory = Column(MutableDict.as_mutable(JSONB), nullable=True)

    # Sign-off that someone checked this trip's money and stock. Stored as WHO
    # and WHEN rather than a bare flag, because that is the substance of an
    # audit — a boolean cannot answer "who signed this off". `is_audited` below
    # derives from it.
    audited_at = Column(DateTime, nullable=True)
    audited_by_uuid = Column(String(36), ForeignKey("user.uuid"), nullable=True)

    # relations
    vehicle = relationship("Vehicle", back_populates="trips")
    workflow_execution = relationship("WorkflowExecution", back_populates="trips")
    stops = relationship("TripStop", back_populates="trip")
    expenses = relationship("Expense", back_populates="trip")

    @hybrid_property
    def is_audited(self):
        """Whether this trip has been signed off.

        Derived rather than stored so the flag and the timestamp can never
        disagree. The expression form lets the list endpoint filter on it in SQL.
        """
        return self.audited_at is not None

    @is_audited.expression
    def is_audited(cls):
        return cls.audited_at.isnot(None)

    def _stop_payments(self):
        """(payment, order) for every live payment taken at this trip's stops.

        order is None for a payment that pays no order (a debit note, say).
        Money from deleted invoices or orders is skipped: legacy voids that
        were deleted without cascading to their payments.
        """
        for stop in self.stops:
            for payment in stop.payments:
                if payment.is_deleted:
                    continue
                inv = payment.invoice
                order = inv.customer_order if inv else None
                if (inv and inv.is_deleted) or (order and order.is_deleted):
                    continue
                yield payment, order

    @hybrid_property
    def expected_cash(self):
        # cash actually collected at this trip's stops (payments tagged to the stop),
        # including payments taken for previously-created orders during the trip.
        # Keyed by currency, since a trip may collect in more than one (USD/SYP).
        # cash_from_trip_sales + cash_from_debt splits it in two.
        totals: dict[str, float] = {}
        for payment, _order in self._stop_payments():
            totals[payment.currency] = totals.get(payment.currency, 0) + payment.amount
        return totals

    def stop_uuid_set(self):
        """This trip's stop uuids. Never None: an office order's
        trip_stop_uuid is None, and must not match an unsaved stop."""
        return {stop.uuid for stop in self.stops if stop.uuid}

    def delivered_order_uuid_set(self):
        """Orders whose goods left the van at one of this trip's stops: a live
        'sale' event tagged to the stop. Includes orders created elsewhere (an
        office pre-order, one written up on an earlier trip) that this trip
        delivered; sold_inventory_map counts their stock the same way."""
        out = set()
        for stop in self.stops:
            for event in stop.vehicle_inventory_events:
                item = event.customer_order_item
                if event.is_deleted or event.event_type != "sale" or item is None or item.is_deleted:
                    continue
                if item.customer_order_uuid:
                    out.add(item.customer_order_uuid)
        return out

    @staticmethod
    def pays_order_sold_on_trip(order, stop_uuids, delivered_order_uuids=frozenset()):
        """THE rule for splitting a trip's cash. A payment is trip revenue when
        the order it pays belongs to this run: created at one of the trip's
        stops, or delivered from the van at one of them (a pre-order paid on
        delivery is a sale of the trip that delivered it, not a debt). It is
        debt collected otherwise: an order whose goods were handed over before
        this trip, or a payment that pays no order. The Expected Cash card and
        the activity tab's debt list both go through here, so they cannot
        disagree."""
        if order is None:
            return False
        return order.trip_stop_uuid in stop_uuids or (
            order.uuid is not None and order.uuid in delivered_order_uuids
        )

    def _split_stop_cash(self):
        """expected_cash in two parts, (from this trip's sales, from old debt),
        per pays_order_sold_on_trip. Both dicts carry every currency
        expected_cash has, 0 where a part is empty, so the two always add up
        to it.
        """
        stop_uuids = self.stop_uuid_set()
        delivered = self.delivered_order_uuid_set()
        sales: dict[str, float] = {}
        debt: dict[str, float] = {}
        for payment, order in self._stop_payments():
            sales.setdefault(payment.currency, 0)
            debt.setdefault(payment.currency, 0)
            bucket = sales if self.pays_order_sold_on_trip(order, stop_uuids, delivered) else debt
            bucket[payment.currency] += payment.amount
        return sales, debt

    @property
    def cash_from_trip_sales(self):
        """Cash taken at this trip's stops for orders sold or delivered on this trip, by currency.

        Cash, not the value of what was sold: a sale left on credit adds
        nothing here (it shows as debt on the order).
        """
        return self._split_stop_cash()[0]

    @property
    def cash_from_debt(self):
        """Cash taken at this trip's stops for orders NOT sold or delivered on this trip, by currency.

        Old debt collected on the road: goods handed over earlier (on a previous
        trip, or from the warehouse) and paid for now.
        """
        return self._split_stop_cash()[1]

    def _expense_totals(self, amount_of):
        """Sum a per-expense figure over this trip's live expenses, by currency.

        A payout is forced to its expense's own currency
        (PayoutDomain.validate_currencies), so the paid figures bucket by the
        expense's currency too — nothing is ever added across currencies. All
        three expense properties below therefore carry the same key set: every
        currency this trip booked a cost in.
        """
        totals: dict[str, float] = {}
        for expense in self.expenses:
            if expense.is_deleted:
                continue
            totals[expense.currency] = totals.get(expense.currency, 0) + amount_of(expense)
        return totals

    @property
    def trip_expenses(self):
        """Costs booked against this trip, keyed by currency — paid or not.

        The face value of the run's costs. It is NOT the cash figure: see
        trip_expenses_paid for what has actually left.
        """
        return self._expense_totals(lambda expense: expense.amount)

    @property
    def trip_expenses_paid(self):
        """Of those costs, the cash that has actually gone out, by currency.

        Sums the live payouts recorded against each expense rather than the
        expense's face value, because only a payout means money left someone's
        pocket. An expense booked but not paid has taken nothing out of the
        run, and a payout since reversed (soft-deleted) has put the cash back.
        """
        return self._expense_totals(lambda expense: expense.amount_paid)

    @property
    def trip_expenses_unpaid(self):
        """Booked but not yet paid, by currency: the rest of trip_expenses.

        Still owed to whoever fronted it, which is a payable — not cash missing
        from the driver. Rounded because it is a difference, and float residue
        would otherwise surface as a phantom outstanding fraction.
        """
        return {
            currency: round(amount, 2)
            for currency, amount in self._expense_totals(
                lambda expense: expense.amount_due
            ).items()
        }

    @property
    def net_expected_cash(self):
        """What should actually come back from the run, per currency.

        expected_cash is what was COLLECTED at the stops. Money spent on the
        road out of that cash — fuel, tolls — is not coming back, so the figure
        to reconcile a driver against is collected minus that spend. Kept
        separate from expected_cash rather than folded into it, because the
        mobile app and existing screens read that field with its current
        meaning.

        The spend deducted is what was PAID, not what was booked. An expense
        with no live payout is a cost the run has not settled; deducting it
        would credit the driver for cash still in their hands.

        A currency can appear in expenses without appearing in collections
        (spent in USD, collected only in SYP), so the keys are the union.
        """
        collected = self.expected_cash
        spent = self.trip_expenses_paid
        return {
            currency: round(collected.get(currency, 0) - spent.get(currency, 0), 2)
            for currency in set(collected) | set(spent)
        }

    @property
    def sold_inventory_map(self):
        """Quantity sold off the vehicle during the trip, per material.

        Derived from the vehicle 'sale' events tagged to this trip's stops (stored
        as negative deltas), returned here as positive amounts. Tagging by stop
        (rather than walking the stops' orders) captures stock handed off for
        previously-created orders that are fulfilled during the trip.
        """
        sold: dict[str, float] = {}
        for stop in self.stops:
            for ev in stop.vehicle_inventory_events:
                if ev.is_deleted:
                    continue
                # a 'sale', or the compensating 'adjustment' a later quantity
                # edit posted for it (tied to the same order line) — together
                # they net to what actually left the van. Counting the sale
                # alone reports the ORIGINAL quantity and flags a phantom
                # reconciliation variance after every edit.
                if ev.event_type != "sale" and not (
                    ev.event_type == "adjustment" and ev.customer_order_item_uuid
                ):
                    continue
                # skip sales of deleted (voided) orders — new voids soft-delete
                # the event itself, but orders deleted before that cascade
                # existed left their sale events alive
                item = ev.customer_order_item
                order = item.customer_order if item else None
                if (item and item.is_deleted) or (order and order.is_deleted):
                    continue
                sold[ev.material_uuid] = sold.get(ev.material_uuid, 0) - ev.quantity
        return sold

    @property
    def inventory_reconciliation(self):
        """Per-material reconciliation of vehicle stock over the trip:
        start snapshot, amount sold, expected end (= start - sold), actual end
        snapshot, and the variance (actual - expected)."""
        start = self.start_inventory or {}
        end = self.end_inventory or {}
        sold = self.sold_inventory_map
        materials = set(start) | set(end) | set(sold)
        result = {}
        for m in materials:
            s = start.get(m, 0) or 0
            sld = sold.get(m, 0) or 0
            expected_end = s - sld
            actual_end = end.get(m)
            result[m] = {
                "start": s,
                "sold": sld,
                "expected_end": expected_end,
                "actual_end": actual_end,
                "variance": (actual_end - expected_end) if actual_end is not None else None,
            }
        return result


class TripStop(Base):
    __tablename__ = "trip_stop"
    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    trip_uuid = Column(String(36), ForeignKey("trip.uuid"), nullable=False)
    coordinates = Column(Geometry("POINT", srid=4326), nullable=False)  # Location of the stop
    notes = Column(Text, nullable=True)
    status = Column(String(120), nullable=False)  # e.g., planned, completed, skipped
    customer_uuid = Column(String(36), ForeignKey("customer.uuid"), nullable=True)  # Optional customer for the stop
    index = Column(Integer, nullable=True)  # Order of the stop in the trip
    outcome = Column(Text, nullable=True)  # e.g., delivered, failed, rescheduled
    sales = Column(MutableDict.as_mutable(JSONB), default=dict, nullable=True)  # Summary of sales at this stop
    trip = relationship("Trip", back_populates="stops")
    customer = relationship("Customer", back_populates="trip_stops")
    customer_orders = relationship("CustomerOrder", back_populates="trip_stop")
    task_execution_uuid = Column(String(36), ForeignKey("task_execution.uuid"), nullable=True)
    # TripStopOrigin: how the stop came onto the trip. NULL on stops older than
    # the column; app/domains/trip/stop_insights.py infers those.
    origin = Column(String(32), nullable=True)
    # Where the driver's phone was at the moment that proves the visit: when a
    # manual stop is added, or when a routed stop is completed. Compared with
    # `coordinates` to catch stops worked from somewhere else.
    driver_coordinates = Column(Geometry("POINT", srid=4326, spatial_index=False), nullable=True)
    driver_accuracy_m = Column(Float, nullable=True)
    # UTC timestamp of the GPS fix itself, which can be older than the request
    driver_located_at = Column(DateTime, nullable=True)

















# ------------------------------
# Vehicle Inventory (independent of warehouse inventory)
# ------------------------------
# These two tables track materials carried on a vehicle. They intentionally have
# NO foreign keys to / from the warehouse Inventory or InventoryEvent tables and
# are not referenced by any warehouse inventory logic, so vehicle stock is fully
# isolated from warehouse stock.

class VehicleInventory(Base):
    __tablename__ = "vehicle_inventory"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    vehicle_uuid = Column(String(36), ForeignKey("vehicle.uuid"), nullable=False)
    material_uuid = Column(String(36), ForeignKey("material.uuid"), nullable=False)
    unit = Column(String(120), nullable=True)  # mirrors material.measure_unit
    notes = Column(Text, nullable=True)
    currency = Column(String(120), nullable=True)
    is_active = Column(Boolean, default=True)
    is_deleted = Column(Boolean, default=False)

    # one active stock row per (vehicle, material)
    __table_args__ = (
        Index(
            "uq_vehicle_inventory_vehicle_material_active",
            "vehicle_uuid", "material_uuid",
            unique=True,
            postgresql_where=text("is_deleted = false"),
        ),
    )

    # relations (backref avoids editing Vehicle/Material)
    vehicle = relationship("Vehicle", backref="vehicle_inventories")
    material = relationship("Material", backref="vehicle_inventories")
    events = relationship("VehicleInventoryEvent", back_populates="vehicle_inventory")

    @hybrid_property
    def current_quantity(self):
        return sum(e.quantity for e in self.events if not e.is_deleted)

    @current_quantity.expression
    def current_quantity(cls):
        return (
            select(func.coalesce(func.sum(VehicleInventoryEvent.quantity), 0))
            .where(
                VehicleInventoryEvent.vehicle_inventory_uuid == cls.uuid,
                VehicleInventoryEvent.is_deleted.is_(False),
            )
            .scalar_subquery()
        )

    @hybrid_property
    def material_name(self):
        return self.material.name if self.material else None

    def __repr__(self):
        return (
            f"<VehicleInventory(uuid={self.uuid}, vehicle_uuid={self.vehicle_uuid}, "
            f"material_uuid={self.material_uuid}, current_quantity={self.current_quantity})>"
        )


class VehicleInventoryEvent(Base):
    __tablename__ = "vehicle_inventory_event"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    vehicle_inventory_uuid = Column(String(36), ForeignKey("vehicle_inventory.uuid"), nullable=False)
    material_uuid = Column(String(36), ForeignKey("material.uuid"), nullable=False)
    event_type = Column(String(120), nullable=False)  # manual, adjustment, unload, sale
    quantity = Column(Float, nullable=False)  # signed delta applied to the balance
    cost_per_unit = Column(Float, nullable=True)
    currency = Column(String(120), nullable=True)
    notes = Column(Text, nullable=True)
    is_deleted = Column(Boolean, default=False)
    # set for trip-driven 'sale' events, linking the decrement to the fulfilled order item
    customer_order_item_uuid = Column(String(36), ForeignKey("customer_order_item.uuid"), nullable=True)
    # trip stop where the stock left the truck (set for sales collected during a trip)
    trip_stop_uuid = Column(String(36), ForeignKey("trip_stop.uuid"), nullable=True)

    # relations
    vehicle_inventory = relationship("VehicleInventory", back_populates="events")
    customer_order_item = relationship("CustomerOrderItem", backref="vehicle_inventory_events")
    trip_stop = relationship("TripStop", backref="vehicle_inventory_events")

    def __repr__(self):
        return (
            f"<VehicleInventoryEvent(uuid={self.uuid}, type={self.event_type}, "
            f"quantity={self.quantity})>"
        )


class LocationPing(Base):
    """A stored location sample for a tracked user. Points recorded during a
    trip carry trip_uuid and are kept forever (they belong to the trip);
    general history points are purged past the configured retention window."""
    __tablename__ = "location_ping"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    user_uuid = Column(String(36), ForeignKey("user.uuid"), nullable=False)
    trip_uuid = Column(String(36), ForeignKey("trip.uuid"), nullable=True)
    # spatial_index=False matches the migration: we query by user/trip + time,
    # not by area, so no GiST index is created
    coordinates = Column(Geometry("POINT", srid=4326, spatial_index=False), nullable=False)
    recorded_at = Column(DateTime, nullable=False)
    speed = Column(Float, nullable=True)      # m/s, as reported by the device
    heading = Column(Float, nullable=True)    # degrees
    accuracy = Column(Float, nullable=True)   # meters
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User")
    trip = relationship("Trip")

    __table_args__ = (
        Index("ix_location_ping_user_recorded", "user_uuid", "recorded_at"),
        Index("ix_location_ping_trip_recorded", "trip_uuid", "recorded_at"),
    )


class LocationTrackingConfig(Base):
    """Single-row global configuration for location tracking storage."""
    __tablename__ = "location_tracking_config"

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    # how often the mobile app publishes a live position while tracking, for
    # every tracked user (moved here from per-user so it is set once, globally)
    live_ping_seconds = Column(Integer, nullable=False, default=15, server_default='15')
    trip_cadence_seconds = Column(Integer, nullable=False, default=30)
    history_cadence_seconds = Column(Integer, nullable=False, default=120)
    history_retention_days = Column(Integer, nullable=False, default=14)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ExchangeRate(Base):
    """One currency pair's rate on one day.

    `rate` is how many units of `to_currency` one unit of `from_currency` buys,
    so USD→SYP is a number in the low hundreds. **SYP here is the NEW pound**,
    the same unit every other SYP amount in this database uses since migration
    f2a7b3d91c05 restated them — see app/domains/exchange_rate/sp_today.py, whose
    source still publishes old pounds and divides on the way in.

    `buy_rate` / `sell_rate` are the two sides of the market when the source
    publishes them (an exchange office buys your dollars at one and sells at the
    other); `rate` is the midpoint we book at. Manual entries may set only
    `rate`, which is why the two sides are nullable.
    """
    __tablename__ = "exchange_rate"
    __table_args__ = (
        # One live rate per pair per day per tenant. Without this a repeated
        # pull would stack duplicates and `find_one` — which uses
        # one_or_none() — would start raising MultipleResultsFound (a 500).
        # Re-pulling the same day updates the row instead.
        Index(
            'uq_exchange_rate_pair_date',
            'account_uuid', 'from_currency', 'to_currency', 'rate_date',
            unique=True,
            postgresql_where=text('is_deleted = false'),
        ),
        # the lookup the transaction form makes: newest rate for a pair
        Index(
            'ix_exchange_rate_pair_date',
            'account_uuid', 'from_currency', 'to_currency', 'rate_date',
        ),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    from_currency = Column(String(12), nullable=False)
    to_currency = Column(String(12), nullable=False)
    rate = Column(Float, nullable=False)
    buy_rate = Column(Float, nullable=True)
    sell_rate = Column(Float, nullable=True)
    # the market day this rate belongs to, not the row's insert time
    rate_date = Column(Date, nullable=False)
    # 'sp-today' when pulled from the site, 'manual' when a user typed it
    source = Column(String(60), nullable=False, default='manual')
    notes = Column(Text, nullable=True)
    is_deleted = Column(Boolean, default=False, nullable=False)


class IdempotencyRecord(Base):
    """The outcome of one client write, keyed by the Idempotency-Key it was sent with.

    A driver on a weak connection can lose the response to a write that the server
    committed, then tap again. The second request carries the same key, so the
    server replays the stored response instead of booking the sale twice. A row is
    'pending' while its request runs and 'done' once a 2xx response is stored; a
    failed request deletes its row so it can be retried.
    """
    __tablename__ = 'idempotency_record'
    __table_args__ = (
        UniqueConstraint('account_uuid', 'key', name='uq_idempotency_record_account_key'),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    user_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True, index=True)
    key = Column(String(80), nullable=False)
    endpoint = Column(String(255), nullable=False)
    state = Column(String(16), nullable=False, default='pending')
    status_code = Column(Integer, nullable=True)
    response_body = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


# --------------------------------------------------------------------------- in-app assistant
#
# Owned by the assistant service (backend/assistant), which reads and writes
# these tables directly; the API only reads them for the super-admin console.
# The service mirrors these definitions in assistant/db.py — keep them in step.
# Platform-wide assistant settings (model, defaults, limits) are a
# PlatformSetting row with key 'assistant'.

class AssistantConversation(Base):
    """A user's one assistant conversation per company, kept until they clear it.
    `messages` is the model's history (provider wire format, pinned to model_id);
    `transcript` is what the chat panel shows (answers, charts, cards)."""
    __tablename__ = 'assistant_conversation'

    owner_key = Column(String(80), primary_key=True)   # '<user_uuid>:<account_uuid>'
    user_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=False, index=True)
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=True, index=True)
    conv_id = Column(String(64), nullable=False)
    model_id = Column(String(80), nullable=False)
    messages = Column(JSONB, nullable=False)
    transcript = Column(JSONB, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class AssistantUsage(Base):
    """One row per answered (or failed) question: what it cost and how long it
    took. Drives the per-company plan allowance and the per-user rate limit."""
    __tablename__ = 'assistant_usage'
    __table_args__ = (
        Index('ix_assistant_usage_account_created', 'account_uuid', 'created_at'),
        Index('ix_assistant_usage_user_created', 'user_uuid', 'created_at'),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=True)
    user_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=False)
    conv_id = Column(String(64), nullable=False)
    model_id = Column(String(80), nullable=False)
    outcome = Column(String(16), nullable=False)          # ok | error
    cost_usd = Column(Float, nullable=False, default=0.0)
    input_tokens = Column(Integer, nullable=False, default=0)
    output_tokens = Column(Integer, nullable=False, default=0)
    cache_read_tokens = Column(Integer, nullable=False, default=0)
    cache_write_tokens = Column(Integer, nullable=False, default=0)
    seconds = Column(Float, nullable=False, default=0.0)
    model_calls = Column(Integer, nullable=False, default=0)
    tool_calls = Column(Integer, nullable=False, default=0)
    voice = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class AssistantAction(Base):
    """Audit log: every write the assistant proposed, the user's decision, and
    what the API answered. The API's own records show the change; this shows it
    came through the assistant and what the user was shown when they approved."""
    __tablename__ = 'assistant_action'
    __table_args__ = (
        Index('ix_assistant_action_account_created', 'account_uuid', 'created_at'),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=True)
    user_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=False, index=True)
    conv_id = Column(String(64), nullable=False)
    tier = Column(String(16), nullable=False)             # write | strong
    method = Column(String(8), nullable=False)
    path = Column(String(255), nullable=False)
    title = Column(String(255), nullable=False)
    summary = Column(JSONB, nullable=True)                # the card's lines, as shown
    body = Column(JSONB, nullable=True)                   # what was sent to the API
    decision = Column(String(16), nullable=False)         # approved | declined
    status_code = Column(Integer, nullable=True)          # the API's answer, when sent
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class AssistantAccountSetting(Base):
    """Per-company assistant switch and plan, set by a platform owner.
    NULL means 'use the platform default' (PlatformSetting 'assistant').
    See assistant/plan.py for what the price and margin mean."""
    __tablename__ = 'assistant_account_setting'

    account_uuid = Column(String(36), ForeignKey('account.uuid'), primary_key=True)
    enabled = Column(Boolean, nullable=True)
    plan_price_usd = Column(Float, nullable=True)   # per billing period
    margin_pct = Column(Float, nullable=True)       # 0 <= margin < 100
    user_messages_per_hour = Column(Integer, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class AssistantPlanChange(Base):
    """Append-only history of the assistant plan settings, so a past billing month
    is priced with the plan in effect when it began. A NULL account_uuid records
    the platform defaults; otherwise the row holds that company's own values
    (NULL fields = follow the platform), exactly as saved."""
    __tablename__ = 'assistant_plan_change'
    __table_args__ = (
        Index('ix_assistant_plan_change_account_effective', 'account_uuid', 'effective_at'),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=True)
    enabled = Column(Boolean, nullable=True)
    plan_price_usd = Column(Float, nullable=True)
    margin_pct = Column(Float, nullable=True)
    effective_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)


class DataBrowserAuditLog(Base):
    """Append-only: who looked at which raw table in the read-only Data Browser,
    with which columns, filters and sort, and when. One row per table-list load
    and per record query (each page, filter or sort change is its own query)."""
    __tablename__ = 'data_browser_audit_log'
    __table_args__ = (
        Index('ix_data_browser_audit_log_account_created', 'account_uuid', 'created_at'),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False)
    user_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=False, index=True)
    action = Column(String(16), nullable=False)           # list_tables | query
    table_name = Column(String(64), nullable=True)        # NULL for list_tables
    columns = Column(JSONB, nullable=True)
    filters = Column(JSONB, nullable=True)
    sort = Column(JSONB, nullable=True)
    page = Column(Integer, nullable=True)
    per_page = Column(Integer, nullable=True)
    result_total = Column(Integer, nullable=True)         # matching rows (the "number of entries")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class InvoiceNumberCounter(Base):
    """The last invoice number handed out per company.

    One row per account, bumped with an atomic upsert (see
    InvoiceDomain.next_invoice_number), so concurrent checkouts serialize on
    this row instead of racing on max(invoice_number) + 1.
    """
    __tablename__ = 'invoice_number_counter'

    account_uuid = Column(String(36), ForeignKey('account.uuid'), primary_key=True)
    last_number = Column(Integer, nullable=False, default=0)


class InvoiceTemplate(Base):
    """How a company's printed invoice looks: paper width, language and the
    header and footer text. A company may keep several (one per printer or per
    branch); the one with is_default is used when the printer does not choose.
    """
    __tablename__ = 'invoice_template'
    __table_args__ = (
        # at most one live default per company
        Index(
            'uq_invoice_template_default',
            'account_uuid',
            unique=True,
            postgresql_where=text('is_default = true AND is_deleted = false'),
        ),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    name = Column(String(120), nullable=False)
    is_default = Column(Boolean, nullable=False, default=False)
    paper_width_mm = Column(Integer, nullable=False)   # 58 or 80
    language = Column(String(8), nullable=False)       # ar, en or both

    company_name = Column(String(200), nullable=True)
    company_name_ar = Column(String(200), nullable=True)
    address = Column(Text, nullable=True)
    address_ar = Column(Text, nullable=True)
    phone = Column(String(60), nullable=True)
    tax_id = Column(String(60), nullable=True)
    # Syrian business registrations printed under the tax number when set
    commercial_register = Column(String(60), nullable=True)   # سجل تجاري
    industrial_register = Column(String(60), nullable=True)   # سجل صناعي
    industrial_decision = Column(String(60), nullable=True)   # قرار صناعي
    footer_text = Column(Text, nullable=True)
    footer_text_ar = Column(Text, nullable=True)

    show_customer = Column(Boolean, nullable=False, default=True)
    show_due_date = Column(Boolean, nullable=False, default=False)
    show_amount_due = Column(Boolean, nullable=False, default=True)
    show_notes = Column(Boolean, nullable=False, default=False)
    # a space at the end for the receiver to sign by hand
    show_signature = Column(Boolean, nullable=False, default=False)
    # print a second copy for the merchant after the customer's original
    print_merchant_copy = Column(Boolean, nullable=False, default=False)

    is_deleted = Column(Boolean, nullable=False, default=False)


class BalanceSheetSnapshot(Base):
    """A saved balance sheet: one per company per calendar month.

    The balance sheet is rebuilt from live records on every read, so a month
    that is later edited (a back-dated payment, a corrected lot) changes its
    numbers. Saving freezes the month-end position for month-to-month
    comparison. Only the latest save of a month is kept: saving again replaces
    the row (uq_balance_sheet_snapshot_account_month).

    `sheets` holds the computed sheet in BOTH currencies ({"USD": ..., "SYP": ...})
    so months compare in either; `cash` and `debt` are what the user typed, in
    `input_currency`.
    """
    __tablename__ = 'balance_sheet_snapshot'
    __table_args__ = (
        UniqueConstraint('account_uuid', 'month', name='uq_balance_sheet_snapshot_account_month'),
    )

    uuid = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    account_uuid = Column(String(36), ForeignKey('account.uuid'), nullable=False, index=True)
    created_by_uuid = Column(String(36), ForeignKey('user.uuid'), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    month = Column(String(7), nullable=False)        # YYYY-MM of as_of
    as_of = Column(Date, nullable=False)
    input_currency = Column(String(3), nullable=False)
    cash = Column(Float, nullable=False, default=0.0)
    debt = Column(Float, nullable=False, default=0.0)
    sheets = Column(JSONB, nullable=False)

    is_deleted = Column(Boolean, nullable=False, default=False)

    created_by = relationship("User", foreign_keys=[created_by_uuid])

    @property
    def created_by_name(self):
        u = self.created_by
        return f"{u.first_name} {u.last_name}".strip() if u else None
