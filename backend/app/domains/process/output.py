"""Correcting a batch's output once it is measured.

A batch is often sold from before its output is known, so it starts from an
estimate. The lot's unit cost is ingredients / output and is worked out on read
from process.data, so the correction has to move both the batch and the lot's
receipt: changing only the receipt leaves the old unit cost and loses the
difference. Units already sold are re-costed by the same change.

The ingredients can be corrected at the same time: a batch that really used
more or less than was recorded. That moves the ingredient lots' stock and the
ingredient cost the output carries, through the same batch record.
"""
import copy
from datetime import datetime
from typing import Optional

from sqlalchemy import and_, func

from app.domains.inventory.domain import InventoryDomain
from app.domains.process.domain import ProcessDomain
from app.dto.batch_output import (
    ActualInput, ActualOutput, BatchInputLine, BatchOutputLine, BatchOutputRead, OutputStatus,
)
from app.dto.inventory_event import InventoryEventType
from app.dto.common_enums import Currency
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError
from models.common import Inventory, InventoryEvent, Material, Process, StockCount, StockCountLine, User

EPS = 1e-9


def snapshot(data: dict, key: str = "outputs") -> list[dict]:
    return [{k: o.get(k) for k in ("material_uuid", "inventory_uuid", "quantity")} for o in data[key]]


def add_history(uow, process: Process, action: str, user_uuid: Optional[str]) -> None:
    # unscoped by account on purpose: an impersonating platform owner's row
    # lives outside the tenant, and the uuid comes from the verified token
    user = uow.session.query(User).filter_by(uuid=user_uuid).one_or_none() if user_uuid else None
    # reassigned, not appended to: SQLAlchemy does not see changes inside a JSON list
    process.output_history = (process.output_history or []) + [{
        "action": action,
        "at": datetime.utcnow().isoformat() + "Z",
        "by_uuid": user_uuid,
        "by_name": f"{user.first_name} {user.last_name}".strip() if user else None,
        "outputs": snapshot(process.data),
        "inputs": snapshot(process.data, "inputs"),
    }]


class BatchOutputDomain:

    @staticmethod
    def _process(uow, uuid: str) -> Process:
        # locked, so two people finalizing at once cannot both apply a change
        process = (
            uow.session.query(Process)
            .filter(Process.uuid == uuid, Process.account_uuid == uow.account_uuid,
                    Process.is_deleted.is_(False))
            .with_for_update()
            .one_or_none()
        )
        if not process:
            raise NotFoundError("Process not found")
        return process

    @staticmethod
    def _receipt(uow, process: Process, lot_uuid: str) -> InventoryEvent:
        events = (
            uow.session.query(InventoryEvent)
            .filter(
                InventoryEvent.account_uuid == uow.account_uuid,
                InventoryEvent.is_deleted.is_(False),
                InventoryEvent.process_uuid == process.uuid,
                InventoryEvent.inventory_uuid == lot_uuid,
                InventoryEvent.affect_original.is_(True),
            )
            .all()
        )
        if len(events) != 1:
            raise BadRequestError("This batch's stock record is missing, so its output cannot be corrected")
        return events[0]

    @staticmethod
    def _line(uow, process: Process, output: dict) -> tuple[BatchOutputLine, float]:
        """One output as it stands, and what its lot holds now."""
        lot = (
            uow.session.query(Inventory)
            .filter(Inventory.uuid == output["inventory_uuid"], Inventory.account_uuid == uow.account_uuid)
            .one_or_none()
        )
        if not lot:
            raise NotFoundError("Inventory not found")
        receipt = BatchOutputDomain._receipt(uow, process, lot.uuid)
        live = [e for e in lot.inventory_events if not e.is_deleted]
        on_hand = sum(e.quantity for e in live)
        alone = all(e.uuid == receipt.uuid for e in live if e.affect_original)
        estimate = next((o["quantity"] for o in process.estimated_outputs or []
                         if o["material_uuid"] == output["material_uuid"]), None)
        material = (
            uow.session.query(Material.name, Material.measure_unit)
            .filter(Material.uuid == output["material_uuid"], Material.account_uuid == uow.account_uuid)
            .one_or_none()
        )
        return BatchOutputLine(
            material_uuid=output["material_uuid"],
            material_name=material.name if material else None,
            unit=material.measure_unit if material else None,
            inventory_uuid=lot.uuid,
            lot_id=lot.lot_id,
            estimated_quantity=estimate,
            current_output=receipt.quantity,
            already_left=round(receipt.quantity - on_hand, 9) if alone else None,
        ), on_hand

    @staticmethod
    def _new_quantities(lines: list[BatchOutputLine], actual: list[ActualOutput]) -> dict[str, float]:
        given = {a.material_uuid: a for a in actual}
        if len(given) != len(actual) or set(given) != {l.material_uuid for l in lines}:
            # ingredient cost is shared by quantity, so one product's output
            # changes the cost of the others: they are finalized together
            raise BadRequestError("Enter the actual output of every product in this batch, once each")
        out = {}
        for line in lines:
            a = given[line.material_uuid]
            if a.quantity is not None:
                out[line.material_uuid] = a.quantity
                continue
            if line.already_left is None:
                raise BadRequestError(
                    "This lot also holds stock from elsewhere. Enter the actual total output instead of what is left")
            total = a.left_now + line.already_left
            if total <= EPS:
                raise BadRequestError("The actual output must be above zero")
            out[line.material_uuid] = total
        return out

    @staticmethod
    def _corrected(process: Process, quantities: dict[str, float], inputs: Optional[list[dict]] = None) -> dict:
        data = copy.deepcopy(dict(process.data))
        for output in data["outputs"]:
            output["quantity"] = quantities[output["material_uuid"]]
        if inputs is not None:
            data["inputs"] = copy.deepcopy(inputs)
        return ProcessDomain.share_inputs(data)

    # ------------------------------------------------------------------ #
    # Ingredients
    # ------------------------------------------------------------------ #

    @staticmethod
    def _lot_stock(uow, process: Process, material_uuid: str) -> list[tuple[str, float, datetime]]:
        """Every lot of one ingredient with what it holds now, oldest first."""
        IE = InventoryEvent
        outputs = {o["inventory_uuid"] for o in process.data["outputs"]}
        rows = (
            uow.session.query(Inventory.uuid, Inventory.created_at, func.coalesce(func.sum(IE.quantity), 0.0))
            .outerjoin(IE, and_(IE.inventory_uuid == Inventory.uuid, IE.account_uuid == uow.account_uuid,
                                IE.is_deleted.is_(False)))
            .filter(Inventory.account_uuid == uow.account_uuid, Inventory.is_deleted.is_(False),
                    Inventory.material_uuid == material_uuid)
            .group_by(Inventory.uuid, Inventory.created_at)
            .order_by(Inventory.created_at.asc(), Inventory.uuid.asc())
            .all()
        )
        return [(uuid, float(qty), at) for uuid, at, qty in rows if uuid not in outputs]

    @staticmethod
    def _ingredients(uow, process: Process) -> list[dict]:
        """Per ingredient: what the batch drew from each lot, and where more could come from.

        More comes from the lots the batch already drew from first, then from
        other lots oldest first, the order the batch was drawn in. Only lots
        that existed when the batch was made count: the extra is booked on the
        batch's own date, and a lot cannot give stock before it was received.
        """
        by_material: dict[str, dict] = {}
        for row in process.data["inputs"]:
            m = by_material.setdefault(row["material_uuid"], {"material_uuid": row["material_uuid"], "drawn": {}})
            m["drawn"][row["inventory_uuid"]] = m["drawn"].get(row["inventory_uuid"], 0.0) + row["quantity"]
        for m in by_material.values():
            stock = BatchOutputDomain._lot_stock(uow, process, m["material_uuid"])
            on_hand = {uuid: qty for uuid, qty, _ in stock}
            m["recorded"] = sum(m["drawn"].values())
            m["own"] = [(lot, max(on_hand.get(lot, 0.0), 0.0)) for lot in m["drawn"]]
            m["others"] = [(uuid, qty) for uuid, qty, at in stock
                           if uuid not in m["drawn"] and qty > EPS and at <= process.created_at]
            m["max"] = m["recorded"] + sum(q for _, q in m["own"]) + sum(q for _, q in m["others"])
            material = (
                uow.session.query(Material.name, Material.measure_unit)
                .filter(Material.uuid == m["material_uuid"], Material.account_uuid == uow.account_uuid)
                .one_or_none()
            )
            m["name"], m["unit"] = (material.name, material.measure_unit) if material else (None, None)
        return list(by_material.values())

    @staticmethod
    def _input_lines(ingredients: list[dict]) -> list[BatchInputLine]:
        return [BatchInputLine(material_uuid=m["material_uuid"], material_name=m["name"], unit=m["unit"],
                               recorded_quantity=round(m["recorded"], 9), max_quantity=round(m["max"], 9))
                for m in ingredients]

    @staticmethod
    def _plan_inputs(ingredients: list[dict], actual: list[ActualInput]) -> tuple[list[dict], dict[str, float]]:
        """The batch's ingredient rows after the correction, and how much more
        (or, negative, less) of each ingredient it used. Writes nothing.

        Less is given back to the lots drawn last; more is drawn first from the
        batch's own lots, then from other lots oldest first.
        """
        given = {a.material_uuid: a.quantity for a in actual}
        known = {m["material_uuid"]: m for m in ingredients}
        if len(given) != len(actual):
            raise BadRequestError("Enter each ingredient once")
        stray = [uuid for uuid in given if uuid not in known]
        if stray:
            raise BadRequestError("Only ingredients this batch already uses can be changed here")

        rows: list[dict] = []
        deltas: dict[str, float] = {}
        for m in ingredients:
            drawn = dict(m["drawn"])
            target = given.get(m["material_uuid"], m["recorded"])
            change = target - m["recorded"]
            if abs(change) > EPS:
                deltas[m["material_uuid"]] = change
            if change < -EPS:
                back = -change
                for lot in reversed(list(drawn)):
                    take = min(drawn[lot], back)
                    drawn[lot] -= take
                    back -= take
            elif change > EPS:
                more = change
                for lot, room in m["own"] + m["others"]:
                    if more <= EPS:
                        break
                    take = min(room, more)
                    if take > EPS:
                        drawn[lot] = drawn.get(lot, 0.0) + take
                        more -= take
                if more > EPS:
                    unit = f" {m['unit']}" if m["unit"] else ""
                    raise BadRequestError(
                        f"At most {m['max']:g}{unit} of {m['name']} can have gone into this batch: "
                        "that is all that was in stock when it was made")
            rows += [{"material_uuid": m["material_uuid"], "inventory_uuid": lot, "quantity": qty}
                     for lot, qty in drawn.items() if qty > EPS]
        if not rows:
            raise BadRequestError("A batch needs at least one ingredient")
        return rows, deltas

    @staticmethod
    def _apply_inputs(uow, process: Process, rows: list[dict]) -> None:
        """Make each ingredient lot's batch event say what the batch now draws from it."""
        def per_lot(items):
            out: dict[str, float] = {}
            for r in items:
                out[r["inventory_uuid"]] = out.get(r["inventory_uuid"], 0.0) + r["quantity"]
            return out

        before, after = per_lot(process.data["inputs"]), per_lot(rows)
        material = {r["inventory_uuid"]: r["material_uuid"] for r in list(process.data["inputs"]) + rows}
        for lot in dict.fromkeys(list(before) + list(after)):
            quantity = after.get(lot, 0.0)
            if abs(quantity - before.get(lot, 0.0)) <= EPS:
                continue
            events = (
                uow.session.query(InventoryEvent)
                .filter(
                    InventoryEvent.account_uuid == uow.account_uuid,
                    InventoryEvent.is_deleted.is_(False),
                    InventoryEvent.process_uuid == process.uuid,
                    InventoryEvent.inventory_uuid == lot,
                    InventoryEvent.affect_original.is_(False),
                )
                .order_by(InventoryEvent.created_at.asc())
                .all()
            )
            if not events:
                # dated with the batch: that is when the ingredient went in
                events = [InventoryEvent(inventory_uuid=lot, material_uuid=material[lot], process_uuid=process.uuid,
                                         event_type=InventoryEventType.PROCESS.value, affect_original=False,
                                         is_deleted=False, quantity=0.0, created_at=process.created_at)]
            first, rest = events[0], events[1:]
            first.quantity = -quantity
            first.is_deleted = quantity <= EPS
            for e in rest:
                e.is_deleted = True
            for e in events:
                uow.inventory_event_repository.save(model=e, commit=False)

    @staticmethod
    def read(uow, uuid: str, currency: Currency, actual: Optional[list[ActualOutput]] = None,
             actual_inputs: Optional[list[ActualInput]] = None) -> BatchOutputRead:
        """The batch's output and ingredients as they stand and, with `actual`,
        what they would become."""
        process = BatchOutputDomain._process(uow, uuid)
        pairs = [BatchOutputDomain._line(uow, process, o) for o in process.data["outputs"]]
        lines = [line for line, _ in pairs]
        ingredients = BatchOutputDomain._ingredients(uow, process)
        input_lines = BatchOutputDomain._input_lines(ingredients)
        if actual is not None:
            quantities = BatchOutputDomain._new_quantities(lines, actual)
            rows, deltas = BatchOutputDomain._plan_inputs(ingredients, actual_inputs or [])
            for line in input_lines:
                line.new_quantity = round(line.recorded_quantity + deltas.get(line.material_uuid, 0.0), 9)
            # unchanged ingredients keep their rows exactly as stored
            rows = rows if deltas else None
            ctx = InventoryDomain.new_cost_context(currency=currency)
            before = ProcessDomain._compute_cost_data(uow, copy.deepcopy(dict(process.data)), ctx)
            after = ProcessDomain._compute_cost_data(uow, BatchOutputDomain._corrected(process, quantities, rows), ctx)
            for (line, on_hand), old, new in zip(pairs, before["outputs"], after["outputs"]):
                line.new_output = quantities[line.material_uuid]
                line.cost_per_unit = old["cost_per_unit"]
                line.new_cost_per_unit = new["cost_per_unit"]
                line.goes_negative = on_hand + line.new_output - line.current_output < -EPS
                if None not in (line.already_left, line.cost_per_unit, line.new_cost_per_unit):
                    line.cost_change_of_left = line.already_left * (line.new_cost_per_unit - line.cost_per_unit)
        return BatchOutputRead(process_uuid=process.uuid, output_status=process.output_status,
                               cost_currency=currency, outputs=lines, inputs=input_lines)

    @staticmethod
    def _refuse_if_counted(uow, process: Process, material_uuids: Optional[list] = None) -> None:
        """A posted count already set this material to what was physically there,
        so moving the batch afterwards would push the books off the shelf."""
        hit = (
            uow.session.query(Material.name)
            .join(StockCountLine, StockCountLine.material_uuid == Material.uuid)
            .join(StockCount, StockCount.uuid == StockCountLine.stock_count_uuid)
            .filter(
                Material.account_uuid == uow.account_uuid,
                StockCount.account_uuid == uow.account_uuid,
                StockCountLine.account_uuid == uow.account_uuid,
                StockCount.status == "posted",
                StockCountLine.is_skipped.is_(False),
                StockCountLine.counted_at >= process.created_at,
                StockCountLine.material_uuid.in_(
                    material_uuids or [o["material_uuid"] for o in process.data["outputs"]]),
            )
            .first()
        )
        if hit:
            raise BadRequestError(
                f"{hit[0]} was counted after this batch was made. Reverse that stock count first")

    @staticmethod
    def finalize(uow, uuid: str, actual: list[ActualOutput], user_uuid: str,
                 actual_inputs: Optional[list[ActualInput]] = None) -> Process:
        process = BatchOutputDomain._process(uow, uuid)
        if process.output_status != OutputStatus.ESTIMATED.value:
            raise BadRequestError("This batch is already final")
        BatchOutputDomain._refuse_if_counted(uow, process)
        lines = [BatchOutputDomain._line(uow, process, o)[0] for o in process.data["outputs"]]
        quantities = BatchOutputDomain._new_quantities(lines, actual)
        rows, input_deltas = BatchOutputDomain._plan_inputs(
            BatchOutputDomain._ingredients(uow, process), actual_inputs or [])
        rows = rows if input_deltas else None
        if input_deltas:
            # a count after the batch saw the ingredient's stock as it was recorded
            BatchOutputDomain._refuse_if_counted(uow, process, list(input_deltas))

        for line in lines:
            receipt = BatchOutputDomain._receipt(uow, process, line.inventory_uuid)
            delta = quantities[line.material_uuid] - receipt.quantity
            receipt.quantity = quantities[line.material_uuid]
            uow.inventory_event_repository.save(model=receipt, commit=False)
            BatchOutputDomain._move_open_counts(uow, process, line.material_uuid, delta)

        if input_deltas:
            BatchOutputDomain._apply_inputs(uow, process, rows)
            for material_uuid, change in input_deltas.items():
                # using more of an ingredient leaves less of it on the shelf
                BatchOutputDomain._move_open_counts(uow, process, material_uuid, -change)

        process.data = BatchOutputDomain._corrected(process, quantities, rows)
        ProcessDomain._calculate_cost_per_unit(uow, process)
        process.output_status = OutputStatus.FINAL.value
        process.finalized_at = datetime.utcnow()
        process.finalized_by_uuid = user_uuid
        add_history(uow, process, "finalized", user_uuid)
        uow.process_repository.save(model=process, commit=False)
        return process

    @staticmethod
    def _move_open_counts(uow, process: Process, material_uuid: str, delta: float) -> None:
        """A count in progress compared the shelf with the estimate; it has to
        compare it with the real output."""
        rows = (
            uow.session.query(StockCountLine)
            .join(StockCount, StockCount.uuid == StockCountLine.stock_count_uuid)
            .filter(
                StockCount.account_uuid == uow.account_uuid,
                StockCountLine.account_uuid == uow.account_uuid,
                StockCount.status == "open",
                StockCountLine.material_uuid == material_uuid,
                StockCountLine.counted_at >= process.created_at,
            )
            .all()
        )
        for row in rows:
            row.system_quantity += delta

    @staticmethod
    def before_delete(uow, process: Process) -> None:
        """Deleting a batch takes its output back and returns its ingredients,
        so a count that saw either has to be told, or refuses."""
        moved: dict[str, float] = {}
        for event in process.inventory_events:
            if not event.is_deleted:
                moved[event.material_uuid] = moved.get(event.material_uuid, 0.0) + event.quantity
        if not moved:
            return
        BatchOutputDomain._refuse_if_counted(uow, process, list(moved))
        for material_uuid, quantity in moved.items():
            BatchOutputDomain._move_open_counts(uow, process, material_uuid, -quantity)

    @staticmethod
    def reopen(uow, uuid: str, user_uuid: str) -> Process:
        process = BatchOutputDomain._process(uow, uuid)
        if process.output_status == OutputStatus.ESTIMATED.value:
            raise BadRequestError("This batch is already open")
        BatchOutputDomain._refuse_if_counted(uow, process)
        if process.estimated_outputs is None:
            # entered as final: what it said until now is the nearest thing to an estimate
            process.estimated_outputs = snapshot(process.data)
        process.output_status = OutputStatus.ESTIMATED.value
        process.finalized_at = None
        process.finalized_by_uuid = None
        add_history(uow, process, "reopened", user_uuid)
        uow.process_repository.save(model=process, commit=False)
        return process
