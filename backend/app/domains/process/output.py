"""Correcting a batch's output once it is measured.

A batch is often sold from before its output is known, so it starts from an
estimate. The lot's unit cost is ingredients / output and is worked out on read
from process.data, so the correction has to move both the batch and the lot's
receipt: changing only the receipt leaves the old unit cost and loses the
difference. Units already sold are re-costed by the same change.
"""
import copy
from datetime import datetime
from typing import Optional

from app.domains.inventory.domain import InventoryDomain
from app.domains.process.domain import ProcessDomain
from app.dto.batch_output import ActualOutput, BatchOutputLine, BatchOutputRead, OutputStatus
from app.dto.common_enums import Currency
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError
from models.common import Inventory, InventoryEvent, Material, Process, StockCount, StockCountLine, User

EPS = 1e-9


def snapshot(data: dict) -> list[dict]:
    return [{k: o.get(k) for k in ("material_uuid", "inventory_uuid", "quantity")} for o in data["outputs"]]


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
    def _corrected(process: Process, quantities: dict[str, float]) -> dict:
        data = copy.deepcopy(dict(process.data))
        for output in data["outputs"]:
            output["quantity"] = quantities[output["material_uuid"]]
        return ProcessDomain.share_inputs(data)

    @staticmethod
    def read(uow, uuid: str, currency: Currency, actual: Optional[list[ActualOutput]] = None) -> BatchOutputRead:
        """The batch's output as it stands and, with `actual`, what it would become."""
        process = BatchOutputDomain._process(uow, uuid)
        pairs = [BatchOutputDomain._line(uow, process, o) for o in process.data["outputs"]]
        lines = [line for line, _ in pairs]
        if actual is not None:
            quantities = BatchOutputDomain._new_quantities(lines, actual)
            ctx = InventoryDomain.new_cost_context(currency=currency)
            before = ProcessDomain._compute_cost_data(uow, copy.deepcopy(dict(process.data)), ctx)
            after = ProcessDomain._compute_cost_data(uow, BatchOutputDomain._corrected(process, quantities), ctx)
            for (line, on_hand), old, new in zip(pairs, before["outputs"], after["outputs"]):
                line.new_output = quantities[line.material_uuid]
                line.cost_per_unit = old["cost_per_unit"]
                line.new_cost_per_unit = new["cost_per_unit"]
                line.goes_negative = on_hand + line.new_output - line.current_output < -EPS
                if None not in (line.already_left, line.cost_per_unit, line.new_cost_per_unit):
                    line.cost_change_of_left = line.already_left * (line.new_cost_per_unit - line.cost_per_unit)
        return BatchOutputRead(process_uuid=process.uuid, output_status=process.output_status,
                               cost_currency=currency, outputs=lines)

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
    def finalize(uow, uuid: str, actual: list[ActualOutput], user_uuid: str) -> Process:
        process = BatchOutputDomain._process(uow, uuid)
        if process.output_status != OutputStatus.ESTIMATED.value:
            raise BadRequestError("This batch is already final")
        BatchOutputDomain._refuse_if_counted(uow, process)
        lines = [BatchOutputDomain._line(uow, process, o)[0] for o in process.data["outputs"]]
        quantities = BatchOutputDomain._new_quantities(lines, actual)

        for line in lines:
            receipt = BatchOutputDomain._receipt(uow, process, line.inventory_uuid)
            delta = quantities[line.material_uuid] - receipt.quantity
            receipt.quantity = quantities[line.material_uuid]
            uow.inventory_event_repository.save(model=receipt, commit=False)
            BatchOutputDomain._move_open_counts(uow, process, line.material_uuid, delta)

        process.data = BatchOutputDomain._corrected(process, quantities)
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
