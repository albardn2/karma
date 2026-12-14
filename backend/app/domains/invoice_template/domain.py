from typing import Optional

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.dto.invoice_template import (
    PRINTABLE_DOTS,
    InvoiceLanguage,
    InvoiceReceipt,
    InvoiceReceiptLine,
    InvoiceReceiptParams,
    InvoiceTemplateCreate,
    InvoiceTemplateRead,
    InvoiceTemplateUpdate,
    PaperWidth,
)
from app.entrypoint.routes.common.errors import NotFoundError
from models.common import Invoice as InvoiceModel
from models.common import InvoiceTemplate as InvoiceTemplateModel

FALLBACK_TEMPLATE_NAME = "Default"


class InvoiceTemplateDomain:

    @staticmethod
    def to_read(row: InvoiceTemplateModel) -> InvoiceTemplateRead:
        fields = {
            name: getattr(row, name)
            for name in InvoiceTemplateRead.model_fields if name != 'printable_dots'
        }
        return InvoiceTemplateRead(
            **fields, printable_dots=PRINTABLE_DOTS[PaperWidth(row.paper_width_mm)]
        )

    @staticmethod
    def _clear_default(uow: SqlAlchemyUnitOfWork, keep_uuid: Optional[str] = None) -> None:
        """Unset the current default so another template can take it; flushed
        first, or the partial unique index sees two defaults at once."""
        for row in uow.invoice_template_repository.find_all(is_default=True, is_deleted=False):
            if row.uuid != keep_uuid:
                row.is_default = False
                uow.invoice_template_repository.save(model=row, commit=False)
        uow.session.flush()

    @staticmethod
    def create(uow: SqlAlchemyUnitOfWork, payload: InvoiceTemplateCreate) -> InvoiceTemplateRead:
        has_live = uow.invoice_template_repository.find_first(is_deleted=False) is not None
        # a company's first template is its default, or printing would ignore it
        is_default = payload.is_default or not has_live
        if is_default:
            InvoiceTemplateDomain._clear_default(uow)
        row = InvoiceTemplateModel(**payload.model_dump(mode='json'))
        row.is_default = is_default
        uow.invoice_template_repository.save(model=row, commit=False)
        uow.session.flush()
        return InvoiceTemplateDomain.to_read(row)

    @staticmethod
    def _get(uow: SqlAlchemyUnitOfWork, uuid: str) -> InvoiceTemplateModel:
        row = uow.invoice_template_repository.find_one(uuid=uuid, is_deleted=False)
        if not row:
            raise NotFoundError(f"Invoice template with uuid {uuid} not found")
        return row

    @staticmethod
    def update(uow: SqlAlchemyUnitOfWork, uuid: str, payload: InvoiceTemplateUpdate) -> InvoiceTemplateRead:
        row = InvoiceTemplateDomain._get(uow, uuid)
        data = payload.model_dump(exclude_unset=True, mode='json')
        if data.get('is_default'):
            InvoiceTemplateDomain._clear_default(uow, keep_uuid=uuid)
        for field, value in data.items():
            setattr(row, field, value)
        uow.invoice_template_repository.save(model=row, commit=False)
        uow.session.flush()
        return InvoiceTemplateDomain.to_read(row)

    @staticmethod
    def delete(uow: SqlAlchemyUnitOfWork, uuid: str) -> InvoiceTemplateRead:
        row = InvoiceTemplateDomain._get(uow, uuid)
        row.is_deleted = True
        row.is_default = False
        uow.invoice_template_repository.save(model=row, commit=False)
        return InvoiceTemplateDomain.to_read(row)

    @staticmethod
    def fallback(uow: SqlAlchemyUnitOfWork) -> InvoiceTemplateRead:
        """The template used before a company saves one of its own: the company
        name on a 58 mm roll, labels in both languages."""
        account = uow.account_repository.find_one(uuid=uow.account_uuid)
        return InvoiceTemplateRead(
            name=FALLBACK_TEMPLATE_NAME,
            is_default=True,
            paper_width_mm=PaperWidth.MM_58,
            language=InvoiceLanguage.BOTH,
            company_name=account.company_name if account else None,
            phone=account.phone_number if account else None,
            printable_dots=PRINTABLE_DOTS[PaperWidth.MM_58],
        )

    @staticmethod
    def resolve(uow: SqlAlchemyUnitOfWork, template_uuid: Optional[str]) -> InvoiceTemplateRead:
        """The template to print with: the one asked for, else the default, else
        the most recently edited one, else the built-in fallback."""
        if template_uuid:
            return InvoiceTemplateDomain.to_read(InvoiceTemplateDomain._get(uow, template_uuid))
        repo = uow.invoice_template_repository
        row = repo.find_first(is_default=True, is_deleted=False)
        if row is None:
            live = repo.find_all(is_deleted=False)
            row = max(live, key=lambda t: t.updated_at, default=None)
        if row is None:
            return InvoiceTemplateDomain.fallback(uow)
        return InvoiceTemplateDomain.to_read(row)

    @staticmethod
    def receipt(uow: SqlAlchemyUnitOfWork, invoice_uuid: str, params: InvoiceReceiptParams) -> InvoiceReceipt:
        invoice: InvoiceModel = uow.invoice_repository.find_one(uuid=invoice_uuid, is_deleted=False)
        if not invoice:
            raise NotFoundError('Invoice not found')
        template = InvoiceTemplateDomain.resolve(uow, params.template_uuid)
        customer = uow.customer_repository.find_one(uuid=invoice.customer_uuid)
        lines = [
            InvoiceReceiptLine(
                material_name=item.material_name,
                quantity=item.quantity,
                unit=item.unit,
                price_per_unit=item.price_per_unit,
                total_price=item.total_price,
            )
            for item in sorted(invoice.invoice_items, key=lambda i: i.created_at)
            if not item.is_deleted
        ]
        return InvoiceReceipt(
            template=template,
            language=params.language or template.language,
            invoice_uuid=invoice.uuid,
            invoice_number=invoice.invoice_number,
            created_at=invoice.created_at,
            currency=invoice.currency,
            customer_name=customer.company_name if template.show_customer and customer else None,
            due_date=invoice.due_date if template.show_due_date else None,
            notes=invoice.notes if template.show_notes else None,
            lines=lines,
            total_amount=invoice.total_amount,
            total_adjusted_amount=invoice.total_adjusted_amount,
            amount_paid=invoice.net_amount_paid if template.show_amount_due else None,
            amount_due=invoice.net_amount_due if template.show_amount_due else None,
        )
