"""Invoice templates and the printed-invoice receipt.

A company's templates decide how its invoices print: which one is used when the
printer does not choose, which fields appear, and in which language.
"""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from app.domains.invoice import domain as invoice_domain

from app.domains.invoice.domain import InvoiceDomain
from app.domains.invoice_template.domain import FALLBACK_TEMPLATE_NAME, InvoiceTemplateDomain
from app.dto.invoice import InvoiceCreate
from app.dto.invoice_template import (
    InvoiceLanguage,
    InvoiceReceiptParams,
    InvoiceTemplateCreate,
    InvoiceTemplateUpdate,
)
from app.entrypoint.routes.common.errors import NotFoundError
from models.common import InvoiceTemplate as InvoiceTemplateModel

COMPANY = "Karma Group"
CUSTOMER = "مركز ظبيان"
OLD = datetime(2026, 12, 1)
NEW = datetime(2026, 12, 10)


def template_row(uuid, is_default=False, updated_at=OLD, **overrides):
    fields = dict(
        uuid=uuid, account_uuid="acc-1", name=uuid, is_default=is_default, paper_width_mm=58,
        language="ar", company_name=COMPANY, company_name_ar=None, address=None, address_ar=None,
        phone=None, tax_id=None, footer_text=None, footer_text_ar=None, show_customer=True,
        show_due_date=False, show_amount_due=True, show_notes=False, show_signature=False,
        print_merchant_copy=False, is_deleted=False, created_by_uuid=None, created_at=OLD, updated_at=updated_at,
    )
    fields.update(overrides)
    return InvoiceTemplateModel(**fields)


class TemplateRepo:
    """In-memory stand-in for the template repository's lookups."""

    def __init__(self, rows):
        self.rows = list(rows)

    def _match(self, row, kwargs):
        return all(getattr(row, k) == v for k, v in kwargs.items())

    def find_all(self, **kwargs):
        return [r for r in self.rows if self._match(r, kwargs)]

    def find_first(self, **kwargs):
        return next(iter(self.find_all(**kwargs)), None)

    def find_one(self, **kwargs):
        return self.find_first(**kwargs)

    def save(self, model, commit=False):
        if model not in self.rows:
            self.rows.append(model)


def uow_with(templates=(), account_name=COMPANY):
    uow = MagicMock()
    uow.account_uuid = "acc-1"
    uow.invoice_template_repository = TemplateRepo(templates)
    uow.account_repository.find_one.return_value = SimpleNamespace(
        company_name=account_name, phone_number="0944 000 000"
    )
    return uow


def defaults(uow):
    return [r.uuid for r in uow.invoice_template_repository.rows if r.is_default and not r.is_deleted]


def create_payload(name, is_default=False):
    return InvoiceTemplateCreate(name=name, paper_width_mm=80, language="both", is_default=is_default)


# --- which template is the default ------------------------------------------

def test_a_company_first_template_becomes_its_default():
    uow = uow_with()

    created = InvoiceTemplateDomain.create(uow, create_payload("first"))

    assert created.is_default, "the only template must be used for printing"


def test_a_later_template_does_not_take_the_default_unless_asked():
    uow = uow_with([template_row("existing", is_default=True)])

    InvoiceTemplateDomain.create(uow, create_payload("second"))

    assert defaults(uow) == ["existing"]


def test_a_new_default_template_replaces_the_old_default():
    uow = uow_with([template_row("old-default", is_default=True)])

    created = InvoiceTemplateDomain.create(uow, create_payload("new-default", is_default=True))

    assert created.is_default
    assert defaults(uow) == [uow.invoice_template_repository.rows[-1].uuid]


def test_making_a_template_the_default_unsets_the_previous_one():
    uow = uow_with([template_row("a", is_default=True), template_row("b")])

    InvoiceTemplateDomain.update(uow, "b", InvoiceTemplateUpdate(is_default=True))

    assert defaults(uow) == ["b"]


def test_deleting_the_default_template_leaves_no_default():
    uow = uow_with([template_row("a", is_default=True)])

    InvoiceTemplateDomain.delete(uow, "a")

    assert defaults(uow) == []


# --- which template prints --------------------------------------------------

@pytest.mark.parametrize(
    "rows, asked, expected",
    [
        ([template_row("a"), template_row("b", is_default=True)], "a", "a"),
        ([template_row("a"), template_row("b", is_default=True)], None, "b"),
        ([template_row("a", updated_at=OLD), template_row("b", updated_at=NEW)], None, "b"),
    ],
    ids=["the template asked for", "else the default", "else the most recently edited"],
)
def test_resolve_picks_the_template_to_print_with(rows, asked, expected):
    resolved = InvoiceTemplateDomain.resolve(uow_with(rows), asked)

    assert resolved.uuid == expected


def test_a_company_without_templates_prints_with_its_name_on_58mm_in_both_languages():
    resolved = InvoiceTemplateDomain.resolve(uow_with(), None)

    assert (resolved.uuid, resolved.name, resolved.company_name) == (None, FALLBACK_TEMPLATE_NAME, COMPANY)
    assert (resolved.paper_width_mm, resolved.printable_dots, resolved.language) == (58, 384, InvoiceLanguage.BOTH)


def test_asking_for_a_deleted_template_is_not_found():
    uow = uow_with([template_row("gone", is_deleted=True)])

    with pytest.raises(NotFoundError):
        InvoiceTemplateDomain.resolve(uow, "gone")


@pytest.mark.parametrize("width, dots", [(58, 384), (80, 576)])
def test_printable_width_in_dots_follows_the_paper(width, dots):
    assert InvoiceTemplateDomain.to_read(template_row("t", paper_width_mm=width)).printable_dots == dots


# --- the receipt -------------------------------------------------------------

def invoice_line(name, quantity, price, created_at, is_deleted=False):
    return SimpleNamespace(
        material_name=name, quantity=quantity, unit="pcs", price_per_unit=price,
        total_price=quantity * price, created_at=created_at, is_deleted=is_deleted,
    )


def uow_for_receipt(template):
    uow = uow_with([template])
    uow.invoice_repository.find_one.return_value = SimpleNamespace(
        uuid="inv-1", invoice_number=1042, created_at=NEW, currency="USD", customer_uuid="c-1",
        due_date=datetime(2026, 12, 20), notes="call first",
        invoice_items=[
            invoice_line("Rice 5kg", 4, 8.0, NEW),
            invoice_line("Sugar 1kg", 10, 2.5, OLD),
            invoice_line("Removed", 1, 99.0, OLD, is_deleted=True),
        ],
        total_amount=57.0, total_adjusted_amount=57.0, net_amount_paid=20.0, net_amount_due=37.0,
    )
    uow.customer_repository.find_one.return_value = SimpleNamespace(company_name=CUSTOMER)
    return uow


def test_receipt_lists_live_lines_in_the_order_they_were_added():
    uow = uow_for_receipt(template_row("t", is_default=True))

    receipt = InvoiceTemplateDomain.receipt(uow, "inv-1", InvoiceReceiptParams())

    assert [(l.material_name, l.quantity, l.price_per_unit, l.total_price) for l in receipt.lines] == [
        ("Sugar 1kg", 10, 2.5, 25.0),
        ("Rice 5kg", 4, 8.0, 32.0),
    ]
    assert (receipt.invoice_number, receipt.total_amount) == (1042, 57.0)


def test_receipt_shows_only_what_the_template_switches_on():
    template = template_row(
        "t", is_default=True,
        show_customer=False, show_due_date=True, show_amount_due=False, show_notes=True,
    )

    receipt = InvoiceTemplateDomain.receipt(uow_for_receipt(template), "inv-1", InvoiceReceiptParams())

    assert receipt.customer_name is None
    assert receipt.due_date == datetime(2026, 12, 20)
    assert (receipt.amount_paid, receipt.amount_due) == (None, None)
    assert receipt.notes == "call first"


def test_receipt_with_default_switches_shows_customer_and_amount_due():
    receipt = InvoiceTemplateDomain.receipt(
        uow_for_receipt(template_row("t", is_default=True)), "inv-1", InvoiceReceiptParams()
    )

    assert receipt.customer_name == CUSTOMER
    assert (receipt.amount_paid, receipt.amount_due) == (20.0, 37.0)
    assert (receipt.due_date, receipt.notes) == (None, None)


@pytest.mark.parametrize(
    "asked, expected",
    [(None, InvoiceLanguage.ARABIC), (InvoiceLanguage.ENGLISH, InvoiceLanguage.ENGLISH)],
    ids=["template language", "language asked for"],
)
def test_receipt_language(asked, expected):
    uow = uow_for_receipt(template_row("t", is_default=True, language="ar"))

    receipt = InvoiceTemplateDomain.receipt(uow, "inv-1", InvoiceReceiptParams(language=asked))

    assert receipt.language == expected


def test_receipt_for_a_missing_invoice_is_not_found():
    uow = uow_for_receipt(template_row("t", is_default=True))
    uow.invoice_repository.find_one.return_value = None

    with pytest.raises(NotFoundError):
        InvoiceTemplateDomain.receipt(uow, "nope", InvoiceReceiptParams())


# --- invoice numbers ---------------------------------------------------------

def test_next_invoice_number_bumps_the_company_counter_in_one_statement():
    next_number = 915
    uow = MagicMock()
    uow.account_uuid = "acc-1"
    uow.session.execute.return_value.scalar_one.return_value = next_number

    number = InvoiceDomain.next_invoice_number(uow)

    statement = str(uow.session.execute.call_args.args[0].compile(dialect=postgresql.dialect()))
    assert number == next_number
    # increment-and-return in one upsert, so concurrent checkouts serialize on the row
    assert "ON CONFLICT (account_uuid) DO UPDATE" in statement, statement
    assert "RETURNING invoice_number_counter.last_number" in statement, statement


def test_a_new_invoice_is_stamped_with_the_next_invoice_number(monkeypatch):
    next_number = 915
    saved = []
    uow = MagicMock()
    uow.invoice_repository.save.side_effect = lambda model, commit: saved.append(model)
    monkeypatch.setattr(InvoiceDomain, "next_invoice_number", staticmethod(lambda _uow: next_number))
    monkeypatch.setattr(invoice_domain.InvoiceRead, "from_orm", staticmethod(lambda model: model))

    InvoiceDomain.create_invoice(
        uow, InvoiceCreate(customer_uuid="c-1", customer_order_uuid="o-1", currency="USD")
    )

    assert [inv.invoice_number for inv in saved] == [next_number]


def test_template_carries_the_business_registration_numbers():
    registrations = dict(
        commercial_register="12345", industrial_register="678", industrial_decision="90/2026",
    )

    read = InvoiceTemplateDomain.to_read(template_row("t", **registrations))

    assert {k: getattr(read, k) for k in registrations} == registrations


def test_template_carries_the_signature_and_merchant_copy_switches():
    switches = dict(show_signature=True, print_merchant_copy=True)

    read = InvoiceTemplateDomain.to_read(template_row("t", **switches))

    assert {k: getattr(read, k) for k in switches} == switches


def test_fallback_template_prints_one_copy_without_a_signature():
    read = InvoiceTemplateDomain.fallback(uow_with())

    assert (read.show_signature, read.print_merchant_copy) == (False, False)
