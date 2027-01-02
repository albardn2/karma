"""A real (SQLite) database for the batch-output and stock-count tests.

The rules under test are mostly queries, so a fake session would only test the
fake. Not collected by pytest: no test_ prefix.
"""
from datetime import datetime, timedelta

from sqlalchemy import create_engine, event as sa_event, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.process.domain import ProcessDomain
from app.dto.process import ProcessCreate
from models.common import (
    CreditNoteItem, CustomerOrder, CustomerOrderItem, DebitNoteItem, Expense, Inventory, InventoryEvent,
    Invoice, InvoiceItem, Material, Payment, Payout, Process, PurchaseOrder, PurchaseOrderItem,
    StockCount, StockCountLine, User, VehicleInventory, VehicleInventoryEvent,
)

ACCOUNT, OTHER = "acct-a", "acct-b"
T0 = datetime(2026, 12, 1, 8)
TABLES = (Material, Inventory, InventoryEvent, Process, StockCount, StockCountLine, VehicleInventory,
          VehicleInventoryEvent, CustomerOrder, CustomerOrderItem, PurchaseOrder, PurchaseOrderItem,
          Invoice, InvoiceItem, Payment, Payout, DebitNoteItem, CreditNoteItem, Expense, User)


@compiles(JSONB, "sqlite")
def _jsonb_as_json(*_a, **_k):
    return "JSON"


class Stock:
    """Builds stock the way the app records it, through one open unit of work."""

    def __init__(self):
        engine = create_engine("sqlite://")
        # reading a warehouse asks PostGIS for its coordinates; none are set here
        sa_event.listen(engine, "connect", lambda c, _r: c.create_function("AsEWKB", 1, lambda _g: None))
        for model in TABLES:
            model.__table__.create(engine)
        with engine.begin() as c:
            # by hand: PostGIS and ARRAY columns do not exist in SQLite
            c.execute(text("CREATE TABLE warehouse (uuid TEXT, account_uuid TEXT, created_by_uuid TEXT, name TEXT, "
                           "address TEXT, coordinates TEXT, created_at DATETIME, notes TEXT, is_deleted BOOLEAN)"))
            c.execute(text("CREATE TABLE customer (uuid TEXT, account_uuid TEXT, category TEXT)"))
            for uuid, account, name in (("w1", ACCOUNT, "Main"), ("w2", ACCOUNT, "Annex"), ("wx", OTHER, "Theirs")):
                c.execute(text("INSERT INTO warehouse (uuid, account_uuid, name, address, is_deleted) "
                               "VALUES (:u, :a, :n, '', 0)"), {"u": uuid, "a": account, "n": name})
        self.uow = SqlAlchemyUnitOfWork(session_factory=sessionmaker(bind=engine), account_uuid=ACCOUNT)
        self.uow.__enter__()
        self.s = self.uow.session
        self.n = 0
        for uuid, kind in (("raw", "raw_material"), ("salt", "raw_material"), ("dough", "prepared"),
                           ("cheese", "product"), ("ketchup", "product"), ("van", "vehicle")):
            self.s.add(Material(uuid=uuid, account_uuid=ACCOUNT, name=uuid.title(), sku=uuid, type=kind,
                                measure_unit="kg", is_deleted=False, created_at=T0))
        self.s.add(Material(uuid="theirs", account_uuid=OTHER, name="Theirs", sku="x", type="product",
                            measure_unit="kg", is_deleted=False, created_at=T0))
        self.s.commit()

    def close(self):
        self.uow.__exit__(None, None, None)

    def lot(self, uuid, material, quantity, cost=None, warehouse="w1", account=ACCOUNT, currency="SYP"):
        """A lot added by hand. Each is newer than the last."""
        self.n += 1
        at = T0 + timedelta(minutes=self.n)
        self.s.add(Inventory(uuid=uuid, account_uuid=account, material_uuid=material, warehouse_uuid=warehouse,
                             lot_id=f"LOT-{uuid}", unit="kg", is_deleted=False, is_active=True, created_at=at))
        self.event(uuid, material, quantity, cost_per_unit=cost, currency=currency if cost is not None else None,
                   affect_original=True, created_at=at, account_uuid=account)
        self.s.flush()
        return uuid

    def event(self, lot, material, quantity, event_type="manual", **kw):
        kw.setdefault("account_uuid", ACCOUNT)
        kw.setdefault("affect_original", False)
        kw.setdefault("created_at", datetime.utcnow())
        e = InventoryEvent(inventory_uuid=lot, material_uuid=material, quantity=quantity, event_type=event_type,
                           is_deleted=False, **kw)
        self.s.add(e)
        self.s.flush()
        return e

    def sell(self, lot, quantity):
        lot = self.s.get(Inventory, lot)
        return self.event(lot.uuid, lot.material_uuid, -quantity, "sale", customer_order_item_uuid="coi")

    def van(self, material, quantity, vehicle="v1", account=ACCOUNT):
        uuid = f"{vehicle}-{material}"
        if not self.s.get(VehicleInventory, uuid):
            self.s.add(VehicleInventory(uuid=uuid, account_uuid=account, vehicle_uuid=vehicle,
                                        material_uuid=material, is_active=True, is_deleted=False, created_at=T0))
        self.s.add(VehicleInventoryEvent(account_uuid=account, vehicle_inventory_uuid=uuid, material_uuid=material,
                                         event_type="manual", quantity=quantity, is_deleted=False,
                                         created_at=datetime.utcnow()))
        self.s.flush()

    def batch(self, inputs, outputs, status="estimated"):
        """{material: quantity} in and out, through the app's own create_process."""
        return ProcessDomain.create_process(self.uow, ProcessCreate(
            type="coated_peanut_batch", output_status=status,
            data={"inputs": [{"material_uuid": m, "quantity": q} for m, q in inputs.items()],
                  "outputs": [{"material_uuid": m, "quantity": q} for m, q in outputs.items()],
                  "output_warehouse_uuid": "w1"}))

    def out_lot(self, process, material):
        return next(o.inventory_uuid for o in process.data.outputs if o.material_uuid == material)

    def on_hand(self, lot):
        self.s.expire_all()
        return self.s.get(Inventory, lot).current_quantity

    def cost(self, lot):
        from app.domains.inventory.domain import InventoryDomain
        self.s.expire_all()
        return InventoryDomain._lot_cost_and_quantity(self.uow, lot, InventoryDomain.new_cost_context())[0]

