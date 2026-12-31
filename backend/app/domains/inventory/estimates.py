"""Which lots carry a cost that is still an estimate.

A lot made by an Estimated batch does, and so does anything later made from it:
its ingredients' cost will move when the first batch is finalized.
"""
from app.dto.batch_output import OutputStatus
from models.common import InventoryEvent, Process


def estimated_processes(uow) -> list[Process]:
    return (
        uow.session.query(Process)
        .filter(
            Process.account_uuid == uow.account_uuid,
            Process.is_deleted.is_(False),
            Process.output_status == OutputStatus.ESTIMATED.value,
        )
        .all()
    )


def estimated_lot_uuids(uow) -> set[str]:
    process_uuids = {p.uuid for p in estimated_processes(uow)}
    lots: set[str] = set()
    seen: set[str] = set()

    def moved(column, uuids, *extra):
        return {
            u for (u,) in uow.session.query(column).filter(
                InventoryEvent.account_uuid == uow.account_uuid,
                InventoryEvent.is_deleted.is_(False),
                InventoryEvent.process_uuid.isnot(None),
                *extra,
            ).distinct()
        } if uuids else set()

    # `seen` ends the walk even where lots and batches form a cycle
    while process_uuids - seen:
        batch = process_uuids - seen
        seen |= batch
        made = moved(InventoryEvent.inventory_uuid, batch,
                     InventoryEvent.process_uuid.in_(batch), InventoryEvent.affect_original.is_(True))
        lots |= made
        process_uuids |= moved(InventoryEvent.process_uuid, made,
                               InventoryEvent.inventory_uuid.in_(made), InventoryEvent.quantity < 0)
    return lots
