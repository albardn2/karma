"""Stock by material: one row per material with its lots nested underneath.

The lot list (`GET /inventory/`) shows one card per lot, so a material with six
lots is six cards spread over pages and nobody can see how much of it there is.
This answers "how much of each thing do we have, and in which lots" in one page.

Totals, sorting and paging happen in SQL: summing a paginated lot list on the
client gives wrong numbers. Cost is the exception. A lot's cost walks its
receipts (purchase prices, process inputs, exchange rates) in Python, so only
the lots of the materials on the current page are costed, never the whole
stock — the same per-lot cost the lot detail and the balance sheet use.
"""
from datetime import date, datetime, timedelta
from math import ceil
from typing import Callable, Iterable, Optional

from sqlalchemy import and_, case, func, or_

from app.dto.common_enums import Currency
from app.dto.material import MaterialType
from app.dto.inventory import (
    InventoryMaterialSummary,
    InventorySummaryLot,
    InventorySummaryPage,
    InventorySummaryParams,
    InventorySummaryTotals,
)
from models.common import Inventory, InventoryEvent, Material, Warehouse

# below this a lot is empty: quantities are float sums of event deltas
EPS = 1e-9
EXPIRING_SOON_DAYS = 30


def _like_term(text: str) -> str:
    """A user's search text as a literal ILIKE pattern ('50%' finds '50%')."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _day(value) -> Optional[str]:
    return value.date().isoformat() if isinstance(value, datetime) else (
        value.isoformat() if isinstance(value, date) else None
    )


def assemble_lots(
    rows: Iterable,
    *,
    warehouse_uuid: Optional[str],
    cost_of: Callable[[str], Optional[float]],
) -> dict[str, dict]:
    """Group lot rows by material: the lot list, its value, and the next lot out.

    `rows` must be every lot of the materials, in EVERY warehouse, oldest first.
    The next-out lot is picked before the warehouse filter on purpose: sales and
    production draw FIFO across all warehouses, so with a warehouse selected the
    oldest lot shown is not necessarily the one stock comes from next.

    Value is quantity x cost per lot. A lot with stock but no knowable cost
    adds nothing and marks the value partial rather than pretending it is free.
    Negative lots are kept and valued (as the balance sheet does): they are a
    data problem someone needs to see, not noise.
    """
    out: dict[str, dict] = {}
    for r in rows:
        m = out.setdefault(r.material_uuid, {
            "lots": [], "value": 0.0, "costed": False, "uncosted": False, "next_seen": False,
        })
        qty = float(r.qty or 0)
        is_next = False
        if not m["next_seen"] and qty > EPS:
            m["next_seen"] = True
            is_next = True
        if warehouse_uuid and r.warehouse_uuid != warehouse_uuid:
            continue

        cost = value = None
        if abs(qty) >= EPS:
            cost = cost_of(r.uuid)
            if cost is None:
                m["uncosted"] = True
            else:
                value = qty * cost
                m["value"] += value
                m["costed"] = True
        m["lots"].append(InventorySummaryLot(
            uuid=r.uuid,
            lot_id=r.lot_id,
            warehouse_uuid=r.warehouse_uuid,
            warehouse_name=r.warehouse_name,
            current_quantity=round(qty, 6),
            original_quantity=round(float(r.original or 0), 6),
            expiration_date=_day(r.expiration_date),
            created_at=r.created_at,
            is_active=bool(r.is_active),
            cost_per_unit=cost,
            value=value,
            is_next_out=is_next,
        ))

    for m in out.values():
        if not m["costed"]:
            # nothing costed: unknown if there was stock to cost, else truly 0
            m["value"] = None if m["uncosted"] else 0.0
        m["value_partial"] = m["costed"] and m["uncosted"]
    return out


def material_summary(
    uow, params: InventorySummaryParams, *, today: Optional[date] = None
) -> tuple[InventorySummaryPage, bool]:
    """The page, and whether costing pulled exchange rates worth committing."""
    from app.domains.inventory.domain import InventoryDomain

    s = uow.session
    acct = uow.account_uuid
    today = today or datetime.utcnow().date()
    day0 = datetime.combine(today, datetime.min.time())
    soon_end = day0 + timedelta(days=EXPIRING_SOON_DAYS + 1)

    # ---- one row per lot: its quantity on hand (raw session: scope by hand) ----
    IE = InventoryEvent
    lot_q = (
        s.query(
            Inventory.uuid.label("uuid"),
            Inventory.material_uuid.label("material_uuid"),
            Inventory.warehouse_uuid.label("warehouse_uuid"),
            Inventory.expiration_date.label("expiration_date"),
            func.coalesce(func.sum(IE.quantity), 0.0).label("qty"),
        )
        .outerjoin(IE, and_(
            IE.inventory_uuid == Inventory.uuid,
            IE.account_uuid == acct,
            IE.is_deleted.is_(False),
        ))
        .filter(Inventory.account_uuid == acct, Inventory.is_deleted.is_(False))
        .group_by(Inventory.uuid, Inventory.material_uuid, Inventory.warehouse_uuid,
                  Inventory.expiration_date)
    )
    if params.warehouse_uuid:
        lot_q = lot_q.filter(Inventory.warehouse_uuid == params.warehouse_uuid)
    lots = lot_q.subquery()

    # ---- one row per material that has (or had) a lot under these filters ----
    stocked = lots.c.qty > EPS
    expired = and_(stocked, lots.c.expiration_date < day0)
    soon = and_(stocked, lots.c.expiration_date >= day0, lots.c.expiration_date < soon_end)
    mat_q = (
        s.query(
            Material.uuid.label("uuid"),
            Material.name.label("name"),
            Material.sku.label("sku"),
            Material.type.label("type"),
            Material.measure_unit.label("unit"),
            func.coalesce(func.sum(lots.c.qty), 0.0).label("on_hand"),
            func.count(case((stocked, 1))).label("lots_in_stock"),
            func.count(func.distinct(case((stocked, lots.c.warehouse_uuid)))).label("warehouses"),
            func.min(case((stocked, lots.c.expiration_date))).label("next_expiry"),
            func.count(case((expired, 1))).label("expired_lots"),
            func.count(case((soon, 1))).label("expiring_soon_lots"),
        )
        .join(lots, lots.c.material_uuid == Material.uuid)
        .filter(Material.account_uuid == acct, Material.is_deleted.is_(False))
        .group_by(Material.uuid, Material.name, Material.sku, Material.type, Material.measure_unit)
    )
    if params.search and params.search.strip():
        term = _like_term(params.search.strip())
        mat_q = mat_q.filter(or_(Material.name.ilike(term, escape="\\"),
                                 Material.sku.ilike(term, escape="\\")))
    on_hand = func.coalesce(func.sum(lots.c.qty), 0.0)
    if params.in_stock is True:
        mat_q = mat_q.having(on_hand > EPS)
    elif params.in_stock is False:
        mat_q = mat_q.having(on_hand <= EPS)
    mats = mat_q.subquery()

    # the type tabs count under every filter except the type itself
    type_counts = {
        t: int(n) for t, n in s.query(mats.c.type, func.count()).group_by(mats.c.type).all()
    }

    filtered = s.query(mats)
    if params.material_type:
        filtered = filtered.filter(mats.c.type == params.material_type)
    fsub = filtered.subquery()
    agg = s.query(
        func.count(),
        func.count(case((fsub.c.on_hand > EPS, 1))),
        func.coalesce(func.sum(fsub.c.lots_in_stock), 0),
        func.coalesce(func.sum(fsub.c.expired_lots), 0),
        func.coalesce(func.sum(fsub.c.expiring_soon_lots), 0),
    ).one()
    total = int(agg[0])
    totals = InventorySummaryTotals(
        materials=total, materials_in_stock=int(agg[1]), lots_in_stock=int(agg[2]),
        expired_lots=int(agg[3]), expiring_soon_lots=int(agg[4]),
    )

    # Every sort groups the same way: materials with stock before those without
    # (an empty row is the least useful), and within each, finished goods first,
    # then prepared, then raw materials — the order an operations manager reads
    # stock in. The chosen sort only orders rows inside a group.
    has_stock = case((mats.c.on_hand > EPS, 0), else_=1)
    type_rank = case(
        (mats.c.type == MaterialType.PRODUCT.value, 0),
        (mats.c.type == MaterialType.PREPARED.value, 1),
        (mats.c.type == MaterialType.RAW_MATERIAL.value, 2),
        else_=3,
    )
    order = [has_stock, type_rank] + {
        "name": [func.lower(mats.c.name)],
        "quantity": [mats.c.on_hand.desc(), func.lower(mats.c.name)],
    }[params.sort]
    page_rows = (
        filtered.order_by(*order, mats.c.uuid)
        .offset((params.page - 1) * params.per_page)
        .limit(params.per_page)
        .all()
    )

    # ---- the lots of this page's materials, every warehouse, oldest first ----
    by_material: dict[str, dict] = {}
    currency = Currency(params.cost_currency or Currency.SYP)
    cost_ctx = InventoryDomain.new_cost_context(currency=currency)
    if page_rows:
        lot_rows = (
            s.query(
                Inventory.uuid.label("uuid"),
                Inventory.material_uuid.label("material_uuid"),
                Inventory.lot_id.label("lot_id"),
                Inventory.warehouse_uuid.label("warehouse_uuid"),
                Warehouse.name.label("warehouse_name"),
                Inventory.expiration_date.label("expiration_date"),
                Inventory.created_at.label("created_at"),
                Inventory.is_active.label("is_active"),
                func.coalesce(func.sum(IE.quantity), 0.0).label("qty"),
                func.coalesce(func.sum(case((IE.affect_original.is_(True), IE.quantity),
                                            else_=0.0)), 0.0).label("original"),
            )
            .outerjoin(IE, and_(
                IE.inventory_uuid == Inventory.uuid,
                IE.account_uuid == acct,
                IE.is_deleted.is_(False),
            ))
            .outerjoin(Warehouse, and_(
                Warehouse.uuid == Inventory.warehouse_uuid,
                Warehouse.account_uuid == acct,
            ))
            .filter(
                Inventory.account_uuid == acct,
                Inventory.is_deleted.is_(False),
                Inventory.material_uuid.in_([r.uuid for r in page_rows]),
            )
            .group_by(Inventory.uuid, Inventory.material_uuid, Inventory.lot_id,
                      Inventory.warehouse_uuid, Warehouse.name, Inventory.expiration_date,
                      Inventory.created_at, Inventory.is_active)
            .order_by(Inventory.created_at.asc(), Inventory.uuid.asc())
            .all()
        )

        def cost_of(lot_uuid: str) -> Optional[float]:
            cost, _ = InventoryDomain._lot_cost_and_quantity(
                uow=uow, inventory_uuid=lot_uuid, ctx=cost_ctx)
            return cost

        by_material = assemble_lots(lot_rows, warehouse_uuid=params.warehouse_uuid, cost_of=cost_of)
        estimated = InventoryDomain.estimated_lots(uow, cost_ctx)
        for m in by_material.values():
            for lot in m["lots"]:
                lot.cost_is_estimated = lot.uuid in estimated

    materials = []
    for r in page_rows:
        m = by_material.get(r.uuid, {"lots": [], "value": 0.0, "value_partial": False})
        materials.append(InventoryMaterialSummary(
            material_uuid=r.uuid,
            material_name=r.name,
            sku=r.sku,
            material_type=r.type,
            unit=r.unit,
            on_hand=round(float(r.on_hand or 0), 6),
            lots_in_stock=int(r.lots_in_stock),
            warehouses=int(r.warehouses),
            next_expiry=_day(r.next_expiry),
            expired_lots=int(r.expired_lots),
            expiring_soon_lots=int(r.expiring_soon_lots),
            value=m["value"],
            value_partial=m["value_partial"],
            lots=m["lots"],
        ))

    page = InventorySummaryPage(
        materials=materials,
        totals=totals,
        type_counts=type_counts,
        expiring_soon_days=EXPIRING_SOON_DAYS,
        cost_currency=currency,
        total_count=total,
        page=params.page,
        per_page=params.per_page,
        pages=ceil(total / params.per_page) if total else 0,
    )
    return page, cost_ctx["rates_ingested"]
