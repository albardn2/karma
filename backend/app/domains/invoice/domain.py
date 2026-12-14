from datetime import datetime

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.dto.invoice import InvoiceCreate
from app.dto.invoice import InvoiceRead
from models.common import Invoice as InvoiceModel
from models.common import InvoiceNumberCounter
from app.dto.invoice import InvoiceStatus
from app.entrypoint.routes.common.errors import NotFoundError

from app.dto.invoice import InvoiceUpdate

from app.entrypoint.routes.common.errors import BadRequestError


class InvoiceDomain:


    @staticmethod
    def create_invoice(uow:SqlAlchemyUnitOfWork, payload: InvoiceCreate) -> dict:
        """
        Create an invoice in the database.
        """
        data = payload.model_dump()
        inv = InvoiceModel(**data)
        inv.invoice_number = InvoiceDomain.next_invoice_number(uow)
        # inv.status = InvoiceStatus.PENDING.value
        inv.currency = payload.currency.value
        uow.invoice_repository.save(model=inv, commit=False)
        return InvoiceRead.from_orm(inv)

    @staticmethod
    def next_invoice_number(uow: SqlAlchemyUnitOfWork) -> int:
        """Hand out the company's next invoice number.

        One upsert that increments and returns in the same statement, so the
        counter row is locked until this transaction ends: a concurrent checkout
        waits for it and gets the following number, never the same one.
        """
        counter = InvoiceNumberCounter.__table__
        stmt = (
            pg_insert(counter)
            .values(account_uuid=uow.account_uuid, last_number=1)
            .on_conflict_do_update(
                index_elements=[counter.c.account_uuid],
                set_={'last_number': counter.c.last_number + 1},
            )
            .returning(counter.c.last_number)
        )
        return uow.session.execute(stmt).scalar_one()

    @staticmethod
    def update_invoice(uow:SqlAlchemyUnitOfWork, uuid: str, payload: InvoiceUpdate) -> InvoiceRead:
        """
        Update an invoice in the database.
        """
        inv = uow.invoice_repository.find_one(uuid=uuid,is_deleted=False)
        if not inv:
            raise NotFoundError('Invoice not found')

        updates = payload.model_dump(exclude_unset=True)
        for field, val in updates.items():
            setattr(inv, field, val)

        uow.invoice_repository.save(model=inv, commit=False)
        return InvoiceRead.from_orm(inv)


    @staticmethod
    def delete_invoice(uow:SqlAlchemyUnitOfWork, uuid: str) -> InvoiceRead:
        """
        Update an invoice in the database.
        """
        inv = uow.invoice_repository.find_one(uuid=uuid,is_deleted=False)
        if not inv:
            raise NotFoundError('Invoice not found')

        InvoiceDomain.validate_delete_invoice(invoice=inv)

        inv.is_deleted = True
        uow.invoice_repository.save(model=inv, commit=False)
        return InvoiceRead.from_orm(inv)

    @staticmethod
    def validate_delete_invoice(
        invoice: InvoiceModel
    ):
        """
        Validate if an invoice can be deleted.
        """
        payments= [
            payment for payment in invoice.payments if not payment.is_deleted
        ]
        if payments:
            raise BadRequestError("Cannot delete an invoice with payments.")

