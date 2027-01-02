"""Turning one counted difference into changes on a material's lots.

People count a material, not its lots, so the books decide which lots move.
"""
from dataclasses import dataclass
from typing import Optional

EPS = 1e-9


@dataclass
class LotBalance:
    uuid: str
    quantity: float
    cost_known: bool


@dataclass
class Allocation:
    changes: dict[str, float]  # lot uuid -> signed change
    # stock found that no lot can price: it needs a lot of its own, at a cost someone
    # enters. Negative when stock is missing but the material has no lot to take it from.
    unplaced: float = 0.0


def allocate(lots: list[LotBalance], difference: float) -> Allocation:
    """`lots` oldest first. The changes and `unplaced` always add up to `difference`.

    Overdrawn lots come back to zero first: after a count the shelf is known, so
    no lot may still owe stock. What remains missing leaves the oldest lots, as
    sales do; what was found joins the newest lot whose cost is known.
    """
    changes: dict[str, float] = {}

    def move(uuid: Optional[str], qty: float) -> None:
        if abs(qty) > EPS:
            changes[uuid] = changes.get(uuid, 0.0) + qty

    remaining = difference
    for lot in lots:
        if lot.quantity < -EPS:
            move(lot.uuid, -lot.quantity)
            remaining += lot.quantity

    if remaining > EPS:
        priced = [lot for lot in lots if lot.cost_known]
        if not priced:
            return Allocation(changes, unplaced=remaining)
        move(priced[-1].uuid, remaining)
        return Allocation(changes)

    short = -remaining
    for lot in lots:
        if short <= EPS:
            break
        if lot.quantity > EPS:
            take = min(lot.quantity, short)
            move(lot.uuid, -take)
            short -= take
    if short > EPS and not lots:
        return Allocation(changes, unplaced=-short)
    if short > EPS:
        # More was sold since the count than the count found: the newest lot
        # carries the overdraft, which is true, and the next count clears it.
        move(lots[-1].uuid, -short)
    return Allocation(changes)
