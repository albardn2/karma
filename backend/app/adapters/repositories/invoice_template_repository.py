from app.adapters.repositories._abstract_repo import AbstractRepository
from models.common import InvoiceTemplate


class InvoiceTemplateRepository(AbstractRepository[InvoiceTemplate]):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._type = InvoiceTemplate
