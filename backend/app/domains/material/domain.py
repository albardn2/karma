from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.dto.material import (
    MaterialCreate,
    MaterialRead,
    MaterialUpdate,
    MaterialListParams,
    MaterialPage
)

from app.entrypoint.routes.common.errors import NotFoundError

from models.common import (
    CustomerOrder as CustomerOrderModel,
    CustomerOrderItem as CustomerOrderItemModel,
    Inventory as InventoryModel,
    Material as MaterialModel,
    PurchaseOrder as PurchaseOrderModel,
    PurchaseOrderItem as PurchaseOrderItemModel,
    VehicleInventory as VehicleInventoryModel,
)
from app.entrypoint.routes.common.errors import BadRequestError

# Quantities are floats summed from events, so "zero" allows rounding noise.
STOCK_ZERO_TOLERANCE = 1e-6


class MaterialDomain:

    # Frozen while a material is in use (see in_use_reasons), because live rows
    # would silently change meaning: open order lines and stock on hand are
    # denominated in measure_unit, and type decides how the material is handled
    # (a PO of a raw_material becomes stock; a product does not). Finished
    # history does not freeze them: order, purchase and lot rows store their
    # own copy of the unit.
    #
    # sku is deliberately NOT here. It is a label, not a unit of account: no
    # table stores a copy of it, and every report joins on material_uuid and
    # reads the current value — so correcting a mistyped code re-labels the
    # history rather than misstating it. It stays globally unique, which
    # update_material checks before writing.
    SENSITIVE_UPDATE_FIELDS = [
        'measure_unit',
        'type'
    ]


    @staticmethod
    def delete_material(uow: SqlAlchemyUnitOfWork, uuid: str) -> MaterialRead:
        m = uow.material_repository.find_one(uuid=uuid,is_deleted=False)
        if not m:
            raise NotFoundError('Material not found')

        reasons = MaterialDomain.in_use_reasons(uow, m)
        if reasons:
            raise BadRequestError('Material cannot be deleted while ' + '; '.join(reasons))

        m.is_deleted = True
        uow.material_repository.save(model=m, commit=False)
        # a deleted material is no longer sold, so its prices leave the price list
        for pricing in uow.pricing_repository.find_all(material_uuid=m.uuid, is_deleted=False):
            pricing.is_deleted = True
            uow.pricing_repository.save(model=pricing, commit=False)
        material_data = MaterialRead.from_orm(m)
        return material_data

    @staticmethod
    def update_material(uow: SqlAlchemyUnitOfWork, uuid: str,payload: MaterialUpdate) -> MaterialRead:
        data    = payload.model_dump(exclude_unset=True, mode='json')
        m = uow.material_repository.find_one(uuid=uuid,is_deleted=False)
        if not m:
            raise NotFoundError('Material not found')

        # Unit, sku and type are frozen once a material is in use — changing
        # them would silently restate existing stock, prices and history. The
        # test is whether the value actually CHANGES, not whether the client
        # mentioned the field: the web form posts the whole material on every
        # save, so keying on presence rejected harmless edits (renaming, or
        # adding a description) for any material that had ever been stocked,
        # priced or ordered — which is nearly all of them.
        # sku is unique across the whole table, so a collision would otherwise
        # surface as an IntegrityError 500 on commit. Checked with a raw query
        # because the constraint is global while the repositories are scoped to
        # one account — a clash with another tenant's code still has to be
        # reported as a clash, not as a server error.
        if 'sku' in data and data['sku'] != m.sku:
            clash = (
                uow.session.query(MaterialModel)
                .filter(
                    MaterialModel.sku == data['sku'],
                    MaterialModel.uuid != m.uuid,
                    MaterialModel.is_deleted == False,  # noqa: E712
                )
                .first()
            )
            if clash:
                raise BadRequestError(f"SKU {data['sku']!r} is already used by another material")

        changed_sensitive = [
            field for field in data
            if field in MaterialDomain.SENSITIVE_UPDATE_FIELDS
            and data[field] != getattr(m, field)
        ]
        reasons = MaterialDomain.in_use_reasons(uow, m) if changed_sensitive else []
        if reasons:
            raise BadRequestError(
                f"Cannot change {', '.join(sorted(changed_sensitive))} while "
                f"{'; '.join(reasons)}. Its name, SKU and description can still be edited."
            )

        for field, val in data.items():
            setattr(m, field, val)
        uow.material_repository.save(model=m, commit=False)

        material_data = MaterialRead.from_orm(m)
        return material_data

    @staticmethod
    def in_use_reasons(uow: SqlAlchemyUnitOfWork, m: MaterialModel) -> list[str]:
        """Why the material's unit and type are frozen and it cannot be deleted;
        empty when neither applies.

        A material is in use while something live depends on it: a customer
        order line on an order that is not deleted, stock in a warehouse lot or
        on a van (negative stock counts: it is unresolved, not empty), or a
        purchase line not yet received, which would bring stock back.
        Received purchases, emptied lots and their events are finished history
        and do not count.
        """
        reasons = []

        order_lines = (
            uow.session.query(CustomerOrderItemModel.uuid)
            .join(CustomerOrderModel, CustomerOrderItemModel.customer_order_uuid == CustomerOrderModel.uuid)
            .filter(
                CustomerOrderItemModel.account_uuid == uow.account_uuid,
                CustomerOrderItemModel.material_uuid == m.uuid,
                CustomerOrderItemModel.is_deleted.is_(False),
                CustomerOrderModel.is_deleted.is_(False),
            )
            .count()
        )
        if order_lines:
            reasons.append(f'it is on {order_lines} customer order line(s)')

        lots = MaterialDomain._non_zero_quantities(uow, InventoryModel, m.uuid)
        if lots:
            reasons.append(f'{len(lots)} warehouse lot(s) still hold {sum(lots):g} in total')

        vans = MaterialDomain._non_zero_quantities(uow, VehicleInventoryModel, m.uuid)
        if vans:
            reasons.append(f'{len(vans)} vehicle(s) still carry {sum(vans):g} in total')

        unreceived = (
            uow.session.query(PurchaseOrderItemModel.uuid)
            .join(PurchaseOrderModel, PurchaseOrderItemModel.purchase_order_uuid == PurchaseOrderModel.uuid)
            .filter(
                PurchaseOrderItemModel.account_uuid == uow.account_uuid,
                PurchaseOrderItemModel.material_uuid == m.uuid,
                PurchaseOrderItemModel.is_deleted.is_(False),
                PurchaseOrderItemModel.is_fulfilled.is_(False),
                PurchaseOrderModel.is_deleted.is_(False),
            )
            .count()
        )
        if unreceived:
            reasons.append(f'{unreceived} purchase order line(s) are not received yet')

        return reasons

    @staticmethod
    def _non_zero_quantities(uow: SqlAlchemyUnitOfWork, stock_model, material_uuid: str) -> list[float]:
        """Current quantity of every live stock row of the material that is not zero."""
        rows = (
            uow.session.query(stock_model.current_quantity)
            .filter(
                stock_model.account_uuid == uow.account_uuid,
                stock_model.material_uuid == material_uuid,
                stock_model.is_deleted.is_(False),
            )
            .all()
        )
        return [qty for (qty,) in rows if abs(qty or 0) > STOCK_ZERO_TOLERANCE]
