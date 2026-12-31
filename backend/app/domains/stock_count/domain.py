"""Physical stock counts and write-offs: the ways to correct a quantity.

Stock lost or found never changes a lot's cost per unit (affect_original stays
False); its value goes to the stock losses and gains line. A batch whose output
was estimated wrongly is a different correction: domains/process/output.py.
"""
from collections import defaultdict
from datetime import datetime
from typing import Optional

from sqlalchemy import func

from app.domains.inventory.domain import InventoryDomain
from app.domains.inventory.estimates import estimated_processes
from app.domains.stock_count.allocation import EPS, Allocation, LotBalance, allocate
from app.dto.common_enums import Currency
from app.dto.inventory import InventoryCreate
from app.dto.inventory_event import InventoryEventType
from app.dto.material import MaterialType
from app.dto.stock_count import (
    CountEntry,
    ReviewEntry,
    ReviewLine,
    StockCountCreate,
    StockCountDetail,
    StockCountLineRead,
    StockCountRead,
    StockCountReview,
    StockCountStatus,
)
from app.dto.stock_reason import StockReason
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError
from models.common import (
    CustomerOrder,
    CustomerOrderItem,
    Inventory,
    InventoryEvent,
    Material,
    PurchaseOrder,
    PurchaseOrderItem,
    StockCount,
    StockCountLine,
    VehicleInventory,
    VehicleInventoryEvent,
    Warehouse,
)

# machines and vans are fixed assets, not stock
STOCK_TYPES = (MaterialType.RAW_MATERIAL.value, MaterialType.PREPARED.value, MaterialType.PRODUCT.value)

# a difference above this share of the expected quantity has to be explained
REASON_THRESHOLD = 0.02


class StockCountDomain:

    # ------------------------------------------------------------------ books

    @staticmethod
    def _lots(uow, material_uuid: str) -> list:
        """(uuid, created_at, quantity) of every lot, oldest first: the order sales draw in."""
        return (
            uow.session.query(
                Inventory.uuid, Inventory.created_at,
                func.coalesce(func.sum(InventoryEvent.quantity), 0.0).label("quantity"),
            )
            .join(InventoryEvent, InventoryEvent.inventory_uuid == Inventory.uuid)
            .filter(
                Inventory.account_uuid == uow.account_uuid,
                InventoryEvent.account_uuid == uow.account_uuid,
                Inventory.is_deleted.is_(False),
                InventoryEvent.is_deleted.is_(False),
                Inventory.material_uuid == material_uuid,
            )
            .group_by(Inventory.uuid, Inventory.created_at)
            .order_by(Inventory.created_at.asc(), Inventory.uuid.asc())
            .all()
        )

    @staticmethod
    def _van_balances(uow, material_uuid: str) -> list[float]:
        return [float(q or 0) for (q,) in (
            uow.session.query(func.sum(VehicleInventoryEvent.quantity))
            .join(VehicleInventory, VehicleInventory.uuid == VehicleInventoryEvent.vehicle_inventory_uuid)
            .filter(
                VehicleInventory.account_uuid == uow.account_uuid,
                VehicleInventoryEvent.account_uuid == uow.account_uuid,
                VehicleInventory.is_deleted.is_(False),
                VehicleInventoryEvent.is_deleted.is_(False),
                VehicleInventory.material_uuid == material_uuid,
            )
            .group_by(VehicleInventory.uuid)
            .all()
        )]

    @staticmethod
    def _held_in(uow, material_uuids: list[str]) -> dict[str, dict[str, str]]:
        """material -> {warehouse uuid: name} for the warehouses with a lot that is not empty."""
        out: dict[str, dict[str, str]] = defaultdict(dict)
        if not material_uuids:
            return out
        rows = (
            uow.session.query(Inventory.material_uuid, Warehouse.uuid, Warehouse.name)
            .join(InventoryEvent, InventoryEvent.inventory_uuid == Inventory.uuid)
            .join(Warehouse, Warehouse.uuid == Inventory.warehouse_uuid)
            .filter(
                Inventory.account_uuid == uow.account_uuid,
                InventoryEvent.account_uuid == uow.account_uuid,
                Warehouse.account_uuid == uow.account_uuid,
                Inventory.is_deleted.is_(False),
                InventoryEvent.is_deleted.is_(False),
                Inventory.material_uuid.in_(material_uuids),
            )
            .group_by(Inventory.uuid, Inventory.material_uuid, Warehouse.uuid, Warehouse.name)
            .having(func.abs(func.sum(InventoryEvent.quantity)) > EPS)
            .all()
        )
        for material_uuid, warehouse_uuid, name in rows:
            out[material_uuid][warehouse_uuid] = name
        return out

    # ------------------------------------------------------------------ reads

    @staticmethod
    def get(uow, uuid: str, *, lock: bool = False) -> StockCount:
        q = uow.session.query(StockCount).filter(
            StockCount.uuid == uuid, StockCount.account_uuid == uow.account_uuid,
            StockCount.is_deleted.is_(False))
        count = (q.with_for_update() if lock else q).one_or_none()
        if not count:
            raise NotFoundError("Stock count not found")
        return count

    @staticmethod
    def _open(uow, uuid: str) -> StockCount:
        count = StockCountDomain.get(uow, uuid, lock=True)
        if count.status != StockCountStatus.OPEN.value:
            raise BadRequestError(f"This stock count is {count.status} and can no longer be changed")
        return count

    @staticmethod
    def _lines(uow, count: StockCount) -> list[tuple[StockCountLine, Material]]:
        return (
            uow.session.query(StockCountLine, Material)
            .join(Material, Material.uuid == StockCountLine.material_uuid)
            .filter(StockCountLine.stock_count_uuid == count.uuid,
                    StockCountLine.account_uuid == uow.account_uuid,
                    Material.account_uuid == uow.account_uuid)
            .order_by(func.lower(Material.name), Material.uuid)
            .all()
        )

    @staticmethod
    def header(uow, count: StockCount) -> dict:
        def name(user):
            return f"{user.first_name} {user.last_name}".strip() if user else None

        total, counted = (
            uow.session.query(func.count(StockCountLine.uuid), func.count(StockCountLine.counted_quantity))
            .filter(StockCountLine.stock_count_uuid == count.uuid,
                    StockCountLine.account_uuid == uow.account_uuid)
            .one()
        )
        return dict(
            uuid=count.uuid, created_at=count.created_at, created_by_name=name(count.created_by),
            warehouse_uuid=count.warehouse_uuid, warehouse_name=count.warehouse.name if count.warehouse else None,
            status=count.status, notes=count.notes, posted_at=count.posted_at,
            posted_by_name=name(count.posted_by), reversed_at=count.reversed_at,
            total_lines=total, counted_lines=counted,
        )

    @staticmethod
    def _line_fields(count: StockCount, line: StockCountLine, material: Material, held: dict) -> dict:
        return dict(
            uuid=line.uuid, material_uuid=material.uuid, material_name=material.name,
            material_type=material.type, sku=material.sku, unit=material.measure_unit,
            counted_quantity=line.counted_quantity, counted_at=line.counted_at, notes=line.notes,
            is_skipped=line.is_skipped,
            also_in_warehouses=sorted(n for w, n in held.get(material.uuid, {}).items()
                                      if w != count.warehouse_uuid),
        )

    @staticmethod
    def detail(uow, count: StockCount) -> StockCountDetail:
        """For the people counting. It carries no expected quantity on purpose:
        anyone who can see it can copy it."""
        rows = StockCountDomain._lines(uow, count)
        held = StockCountDomain._held_in(uow, [m.uuid for _, m in rows])
        return StockCountDetail(
            **StockCountDomain.header(uow, count),
            lines=[StockCountLineRead(**StockCountDomain._line_fields(count, l, m, held)) for l, m in rows])

    # --------------------------------------------------------------- counting

    @staticmethod
    def create(uow, payload: StockCountCreate) -> StockCount:
        if not uow.warehouse_repository.find_one(uuid=payload.warehouse_uuid, is_deleted=False):
            raise NotFoundError("Warehouse not found")

        q = uow.session.query(Material).filter(
            Material.account_uuid == uow.account_uuid, Material.is_deleted.is_(False),
            Material.type.in_(STOCK_TYPES))
        if payload.material_uuids:
            wanted = set(payload.material_uuids)
            materials = q.filter(Material.uuid.in_(wanted)).all()
            if len(materials) != len(wanted):
                raise BadRequestError("Some of the chosen materials do not exist or are not stock")
        else:
            if payload.material_types:
                q = q.filter(Material.type.in_(payload.material_types))
            stocked = uow.session.query(Inventory.material_uuid).filter(
                Inventory.account_uuid == uow.account_uuid, Inventory.is_deleted.is_(False))
            materials = q.filter(Material.uuid.in_(stocked)).all()
        if not materials:
            raise BadRequestError("There is nothing to count for this choice")

        # Two open counts of one material would each book the same difference.
        busy = (
            uow.session.query(Material.name)
            .join(StockCountLine, StockCountLine.material_uuid == Material.uuid)
            .join(StockCount, StockCount.uuid == StockCountLine.stock_count_uuid)
            .filter(StockCount.account_uuid == uow.account_uuid, StockCount.status == StockCountStatus.OPEN.value,
                    StockCount.is_deleted.is_(False), StockCountLine.is_skipped.is_(False),
                    Material.uuid.in_([m.uuid for m in materials]))
            .order_by(Material.name)
            .all()
        )
        if busy:
            names = ", ".join(n for (n,) in busy[:5])
            raise BadRequestError(f"Already in another open count: {names}. Post or cancel that count first")

        count = StockCount(account_uuid=uow.account_uuid, created_by_uuid=payload.created_by_uuid,
                           warehouse_uuid=payload.warehouse_uuid, notes=payload.notes,
                           status=StockCountStatus.OPEN.value)
        uow.session.add(count)
        uow.session.flush()
        for m in materials:
            uow.session.add(StockCountLine(account_uuid=uow.account_uuid, stock_count_uuid=count.uuid,
                                           material_uuid=m.uuid))
        uow.session.flush()
        return count

    @staticmethod
    def _pick(uow, count: StockCount, entries: list) -> list[tuple]:
        lines = {l.uuid: l for l, _ in StockCountDomain._lines(uow, count)}
        out = []
        for entry in entries:
            if entry.line_uuid not in lines:
                raise NotFoundError("Stock count line not found")
            out.append((lines[entry.line_uuid], entry))
        return out

    @staticmethod
    def enter(uow, uuid: str, entries: list[CountEntry], user_uuid: str) -> StockCount:
        """Record what was counted, and what the books said at that moment.
        Entering a line again is a recount, so it takes a fresh reading."""
        count = StockCountDomain._open(uow, uuid)
        for line, entry in StockCountDomain._pick(uow, count, entries):
            line.counted_quantity = entry.counted_quantity
            if "notes" in entry.model_fields_set:
                line.notes = entry.notes
            if entry.counted_quantity is None:
                line.counted_at = line.counted_by_uuid = line.system_quantity = line.vehicle_quantity = None
                line.vehicle_negative = False
                continue
            vans = StockCountDomain._van_balances(uow, line.material_uuid)
            line.counted_at = datetime.utcnow()
            line.counted_by_uuid = user_uuid
            line.system_quantity = float(sum(l.quantity for l in StockCountDomain._lots(uow, line.material_uuid)))
            line.vehicle_quantity = sum(vans)
            line.vehicle_negative = any(v < -EPS for v in vans)
        uow.session.flush()
        return count

    @staticmethod
    def cancel(uow, uuid: str) -> StockCount:
        count = StockCountDomain._open(uow, uuid)
        count.status = StockCountStatus.CANCELLED.value
        uow.session.flush()
        return count

    @staticmethod
    def open_orders(uow) -> dict:
        """What still has to be entered before a count: goods that left or
        arrived without the books knowing show up as a difference."""
        orders = (
            uow.session.query(CustomerOrder.uuid, CustomerOrder.created_at)
            .join(CustomerOrderItem, CustomerOrderItem.customer_order_uuid == CustomerOrder.uuid)
            .filter(CustomerOrder.account_uuid == uow.account_uuid,
                    CustomerOrderItem.account_uuid == uow.account_uuid,
                    CustomerOrder.is_deleted.is_(False), CustomerOrderItem.is_deleted.is_(False),
                    CustomerOrderItem.is_fulfilled.is_(False))
            .group_by(CustomerOrder.uuid, CustomerOrder.created_at)
        )
        purchases = (
            uow.session.query(PurchaseOrder.uuid, PurchaseOrder.created_at)
            .join(PurchaseOrderItem, PurchaseOrderItem.purchase_order_uuid == PurchaseOrder.uuid)
            .filter(PurchaseOrder.account_uuid == uow.account_uuid,
                    PurchaseOrderItem.account_uuid == uow.account_uuid,
                    PurchaseOrder.is_deleted.is_(False), PurchaseOrderItem.is_deleted.is_(False),
                    PurchaseOrderItem.is_fulfilled.is_(False))
            .group_by(PurchaseOrder.uuid, PurchaseOrder.created_at)
        )

        def listing(q, date_col):
            return {"count": q.count(),
                    "oldest": [{"uuid": u, "created_at": at.isoformat() + "Z"}
                               for u, at in q.order_by(date_col.asc()).limit(10)]}

        return {"customer_orders": listing(orders, CustomerOrder.created_at),
                "purchase_orders": listing(purchases, PurchaseOrder.created_at)}

    # ----------------------------------------------------------- review, post

    @staticmethod
    def annotate(uow, uuid: str, entries: list[ReviewEntry]) -> StockCount:
        count = StockCountDomain._open(uow, uuid)
        for line, entry in StockCountDomain._pick(uow, count, entries):
            for field in entry.model_fields_set - {"line_uuid"}:
                value = getattr(entry, field)
                if field == "is_skipped":
                    value = bool(value)
                setattr(line, field, getattr(value, "value", value))
        uow.session.flush()
        return count

    @staticmethod
    def _plan(uow, line: StockCountLine, ctx: dict) -> tuple[float, Allocation, dict[str, Optional[float]]]:
        """The line's difference, how it lands on the lots, and those lots' costs."""
        difference = line.counted_quantity - (line.system_quantity - line.vehicle_quantity)
        # a lot that arrived after the count was not on the shelf that was counted
        lots = [l for l in StockCountDomain._lots(uow, line.material_uuid) if l.created_at <= line.counted_at]
        costs = {
            l.uuid: InventoryDomain._lot_cost_and_quantity(uow=uow, inventory_uuid=l.uuid, ctx=ctx)[0]
            for l in lots
        } if abs(difference) > EPS or any(l.quantity < -EPS for l in lots) else {l.uuid: None for l in lots}
        plan = allocate([LotBalance(l.uuid, float(l.quantity), costs[l.uuid] is not None) for l in lots], difference)
        return difference, plan, costs

    @staticmethod
    def _review_line(uow, count, line, material, held, estimated, ctx) -> ReviewLine:
        out = ReviewLine(
            **StockCountDomain._line_fields(count, line, material, held),
            system_quantity=line.system_quantity, vehicle_quantity=line.vehicle_quantity,
            reason=line.reason, entered_cost_per_unit=line.cost_per_unit, entered_currency=line.currency,
        )
        if line.counted_quantity is None or line.is_skipped:
            return out
        out.expected_quantity = line.system_quantity - line.vehicle_quantity
        out.difference = line.counted_quantity - out.expected_quantity

        if count.status == StockCountStatus.OPEN.value:
            _, plan, costs = StockCountDomain._plan(uow, line, ctx)
            moves = [(q, costs[lot]) for lot, q in plan.changes.items()]
            if plan.unplaced < 0:
                out.problems.append("recount")
            elif plan.unplaced:
                has_cost = line.cost_per_unit is not None and line.currency is not None
                moves.append((plan.unplaced, InventoryDomain._unit_cost_in_target(
                    uow=uow, ctx=ctx, unit_cost=line.cost_per_unit, source_currency=line.currency,
                    on=line.counted_at) if has_cost else None))
                if not has_cost:
                    out.problems.append("needs_cost")
            # a batch started after the count changes nothing about it
            out.estimated_process_uuids = [p.uuid for p in estimated.get(line.material_uuid, [])
                                           if p.created_at <= line.counted_at]
            if out.estimated_process_uuids:
                out.problems.append("estimated_batch")
            if line.vehicle_negative:
                out.problems.append("negative_van")
            if line.reason is None and abs(out.difference) > max(REASON_THRESHOLD * abs(out.expected_quantity), EPS):
                out.problems.append("needs_reason")
        else:
            moves = [
                (e.quantity, InventoryDomain._lot_cost_and_quantity(uow=uow, inventory_uuid=e.inventory_uuid, ctx=ctx)[0])
                for e in uow.session.query(InventoryEvent).filter(
                    InventoryEvent.account_uuid == uow.account_uuid,
                    InventoryEvent.is_deleted.is_(False),
                    InventoryEvent.stock_count_line_uuid == line.uuid)
            ]
        if all(cost is not None for _, cost in moves):
            out.value = sum(q * cost for q, cost in moves)
            if abs(out.difference) > EPS:
                out.cost_per_unit = out.value / out.difference
        return out

    @staticmethod
    def review(uow, count: StockCount, currency: Currency) -> StockCountReview:
        rows = StockCountDomain._lines(uow, count)
        held = StockCountDomain._held_in(uow, [m.uuid for _, m in rows])
        estimated: dict[str, list] = defaultdict(list)
        for p in estimated_processes(uow):
            for output in p.data["outputs"]:
                estimated[output["material_uuid"]].append(p)
        ctx = InventoryDomain.new_cost_context(currency=currency)
        lines = [StockCountDomain._review_line(uow, count, l, m, held, estimated, ctx) for l, m in rows]
        moving = [l for l in lines if l.difference is not None]
        return StockCountReview(
            **StockCountDomain.header(uow, count), cost_currency=currency, lines=lines,
            total_value=sum(l.value or 0.0 for l in moving),
            uncosted_lines=sum(1 for l in moving if l.value is None),
            can_post=(count.status == StockCountStatus.OPEN.value and bool(moving)
                      and not any(l.problems for l in moving)),
        )

    PROBLEMS = {
        "estimated_batch": "has a batch whose output is still estimated; finalize it or skip the material",
        "negative_van": "a van showed less than zero; correct the van, then count it again",
        "needs_reason": "needs a reason",
        "needs_cost": "needs a cost for the stock found",
        "recount": "its stock changed since; count it again",
    }

    @staticmethod
    def _event(uow, *, lot_uuid, material_uuid, quantity, event_type, reason, user_uuid, at=None,
               line_uuid=None, notes=None, **extra) -> InventoryEvent:
        event = InventoryEvent(
            account_uuid=uow.account_uuid, created_by_uuid=user_uuid, inventory_uuid=lot_uuid,
            material_uuid=material_uuid, event_type=event_type.value, quantity=quantity,
            reason=reason or StockReason.UNKNOWN.value, stock_count_line_uuid=line_uuid, notes=notes,
            created_at=at or datetime.utcnow(), affect_original=extra.pop("affect_original", False), **extra)
        uow.inventory_event_repository.save(model=event, commit=False)
        return event

    @staticmethod
    def post(uow, uuid: str, user_uuid: str) -> StockCount:
        count = StockCountDomain._open(uow, uuid)
        review = StockCountDomain.review(uow, count, Currency.SYP)
        moving = [l for l in review.lines if l.difference is not None]
        if not moving:
            raise BadRequestError("Nothing has been counted yet")
        blocked = [f"{l.material_name}: {StockCountDomain.PROBLEMS[p]}" for l in moving for p in l.problems]
        if blocked:
            raise BadRequestError("This count cannot be posted yet. " + ". ".join(blocked))

        ctx = InventoryDomain.new_cost_context()
        for line, _ in StockCountDomain._lines(uow, count):
            if line.counted_quantity is None or line.is_skipped:
                continue
            _, plan, _ = StockCountDomain._plan(uow, line, ctx)
            # dated when the shelf was counted: a December count posted in January is December's loss
            common = dict(material_uuid=line.material_uuid, event_type=InventoryEventType.STOCK_COUNT,
                          reason=line.reason, user_uuid=user_uuid, at=line.counted_at, line_uuid=line.uuid,
                          notes=line.notes)
            for lot_uuid, quantity in plan.changes.items():
                StockCountDomain._event(uow, lot_uuid=lot_uuid, quantity=quantity, **common)
            if plan.unplaced:
                lot = InventoryDomain.create_inventory(uow=uow, payload=InventoryCreate(
                    material_uuid=line.material_uuid, warehouse_uuid=count.warehouse_uuid,
                    created_by_uuid=user_uuid, notes="Found in a stock count"))
                StockCountDomain._event(uow, lot_uuid=lot.uuid, quantity=plan.unplaced, affect_original=True,
                                        cost_per_unit=line.cost_per_unit, currency=line.currency, **common)

        count.status = StockCountStatus.POSTED.value
        count.posted_at = datetime.utcnow()
        count.posted_by_uuid = user_uuid
        uow.session.flush()
        return count

    @staticmethod
    def reverse(uow, uuid: str, user_uuid: str) -> StockCount:
        count = StockCountDomain.get(uow, uuid, lock=True)
        if count.status != StockCountStatus.POSTED.value:
            raise BadRequestError("Only a posted stock count can be reversed")
        lines = [l for l, _ in StockCountDomain._lines(uow, count)
                 if l.counted_quantity is not None and not l.is_skipped]
        for line in lines:
            # A later count compared the shelf with books that include this one,
            # so undoing this one underneath it would leave the later one wrong.
            later = (
                uow.session.query(Material.name)
                .join(StockCountLine, StockCountLine.material_uuid == Material.uuid)
                .join(StockCount, StockCount.uuid == StockCountLine.stock_count_uuid)
                .filter(StockCount.account_uuid == uow.account_uuid, StockCount.uuid != count.uuid,
                        StockCount.status.in_((StockCountStatus.OPEN.value, StockCountStatus.POSTED.value)),
                        StockCountLine.is_skipped.is_(False),
                        StockCountLine.material_uuid == line.material_uuid,
                        StockCountLine.counted_at > count.posted_at)
                .first()
            )
            if later:
                raise BadRequestError(f"{later[0]} was counted again since. Reverse or cancel the later count first")

        events = (
            uow.session.query(InventoryEvent)
            .filter(InventoryEvent.account_uuid == uow.account_uuid, InventoryEvent.is_deleted.is_(False),
                    InventoryEvent.stock_count_line_uuid.in_([l.uuid for l in lines]))
            .all()
        )
        for event in events:
            event.is_deleted = True
        uow.session.flush()
        for event in events:
            if not event.affect_original:
                continue
            # a lot this count created goes too, unless stock has already left it
            others = uow.session.query(InventoryEvent.uuid).filter(
                InventoryEvent.account_uuid == uow.account_uuid, InventoryEvent.is_deleted.is_(False),
                InventoryEvent.inventory_uuid == event.inventory_uuid).first()
            if not others:
                event.inventory.is_deleted = True

        count.status = StockCountStatus.REVERSED.value
        count.reversed_at = datetime.utcnow()
        count.reversed_by_uuid = user_uuid
        uow.session.flush()
        return count

    # -------------------------------------------------------------- write-off

    @staticmethod
    def write_off(uow, inventory: Inventory, reason: StockReason, user_uuid: str,
                  notes: Optional[str] = None) -> tuple[InventoryEvent, float]:
        """Bring one lot to exactly zero. Returns the event and what the lot held.

        The quantity is read here, not taken from the caller: a page loaded a
        minute ago may show a stale figure. An overdrawn lot is corrected
        upwards by the same rule.
        """
        remaining = inventory.current_quantity or 0
        # not == 0: quantities are floats built by summing events
        if abs(remaining) < EPS:
            raise BadRequestError("This lot is already at zero")
        if any(output.get("inventory_uuid") == inventory.uuid
               for p in estimated_processes(uow) for output in p.data["outputs"]):
            raise BadRequestError("This lot's batch is still estimated. Finalize its output first")
        counting = (
            uow.session.query(StockCountLine.uuid)
            .join(StockCount, StockCount.uuid == StockCountLine.stock_count_uuid)
            .filter(StockCount.account_uuid == uow.account_uuid, StockCount.status == StockCountStatus.OPEN.value,
                    StockCountLine.is_skipped.is_(False), StockCountLine.counted_quantity.isnot(None),
                    StockCountLine.material_uuid == inventory.material_uuid)
            .first()
        )
        if counting:
            # the count already sees this stock as missing: it would be lost twice
            raise BadRequestError("This material is in an open stock count. Post or cancel the count first")
        event = StockCountDomain._event(
            uow, lot_uuid=inventory.uuid, material_uuid=inventory.material_uuid, quantity=-remaining,
            event_type=InventoryEventType.WRITE_OFF, reason=reason.value, user_uuid=user_uuid,
            notes=notes or f"Written off (was {remaining:g})")
        return event, remaining
