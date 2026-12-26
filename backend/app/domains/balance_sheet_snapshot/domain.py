"""Month-end balance sheet snapshots: one per company per month, the latest
save winning, so the position can be compared month to month."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import text

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.exchange_rate.converter import CurrencyConverter
from app.domains.reporting.balance_sheet import build_balance_sheet
from app.dto.balance_sheet_snapshot import (
    BalanceSheetSnapshotCreate,
    BalanceSheetSnapshotPage,
    BalanceSheetSnapshotRead,
)
from app.dto.common_enums import Currency
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError
from models.common import BalanceSheetSnapshot as SnapshotModel

# what a saved sheet keeps: enough to redraw and compare it, not the Excel rows
_KEEP = ("target_currency", "filters", "sections", "total_liabilities_and_equity", "stock", "unconverted")


def month_of(d) -> str:
    return d.strftime("%Y-%m")


def read(model: SnapshotModel, currency: Currency, replaced: bool | None = None) -> BalanceSheetSnapshotRead:
    dto = BalanceSheetSnapshotRead.model_validate(model)
    dto.sheet = (model.sheets or {}).get(currency.value)
    dto.replaced = replaced
    return dto


class BalanceSheetSnapshotDomain:

    @staticmethod
    def save(uow: SqlAlchemyUnitOfWork, payload: BalanceSheetSnapshotCreate) -> BalanceSheetSnapshotRead:
        # one day of slack: the browser picks "today" from the local clock, and
        # after local midnight east of UTC that is already tomorrow in UTC
        if payload.as_of > datetime.utcnow().date() + timedelta(days=1):
            raise BadRequestError("A balance sheet can only be saved for today or an earlier day")
        entered = Currency(payload.target_currency)

        # Compute the sheet in both currencies so months compare in either. The
        # typed-in cash and debt are converted at the as-of day's rate; if no
        # rate is known the other currency is simply not stored.
        sheets = {}
        for ccy in Currency:
            if ccy == entered:
                cash, debt = payload.cash, payload.debt
            else:
                conv = CurrencyConverter(uow, ccy)
                cash = conv.convert(payload.cash, entered.value, payload.as_of)
                debt = conv.convert(payload.debt, entered.value, payload.as_of)
                if cash is None or debt is None:
                    continue
            full = build_balance_sheet(uow, as_of=payload.as_of, target=ccy, cash=cash, debt=debt)
            sheets[ccy.value] = {k: full[k] for k in _KEEP}

        month = month_of(payload.as_of)
        # Two people saving the same month at once would both miss below and
        # both insert, and the second would hit the unique (account, month)
        # constraint as a 500. The lock serialises them for this transaction:
        # the second waits, then finds and replaces the first one's row.
        uow.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
            {"k": f"balance_sheet_snapshot:{uow.account_uuid}:{month}"},
        )
        repo = uow.balance_sheet_snapshot_repository
        existing = repo.find_first(month=month)  # a deleted save of the month is reused, not duplicated
        replaced = bool(existing and not existing.is_deleted)
        model = existing or SnapshotModel(month=month)
        model.as_of = payload.as_of
        model.input_currency = entered.value
        model.cash = payload.cash
        model.debt = payload.debt
        model.sheets = sheets
        model.created_by_uuid = payload.created_by_uuid  # who saved this version
        model.is_deleted = False
        # updated_at is when this version was saved; created_at the month's first save
        model.updated_at = datetime.utcnow()
        repo.save(model=model, commit=False)
        uow.session.flush()
        return read(model, entered, replaced=replaced)

    @staticmethod
    def list(uow: SqlAlchemyUnitOfWork, currency: Currency, page: int, per_page: int) -> BalanceSheetSnapshotPage:
        q = (
            uow.session.query(SnapshotModel)
            .filter(SnapshotModel.account_uuid == uow.account_uuid, SnapshotModel.is_deleted.is_(False))
        )
        total = q.count()
        rows = q.order_by(SnapshotModel.month.desc()).offset((page - 1) * per_page).limit(per_page).all()
        return BalanceSheetSnapshotPage(
            snapshots=[read(m, currency) for m in rows], total=total, page=page, per_page=per_page
        )

    @staticmethod
    def get(uow: SqlAlchemyUnitOfWork, uuid: str, currency: Currency) -> BalanceSheetSnapshotRead:
        m = uow.balance_sheet_snapshot_repository.find_one(uuid=uuid, is_deleted=False)
        if not m:
            raise NotFoundError("Saved balance sheet not found")
        return read(m, currency)

    @staticmethod
    def delete(uow: SqlAlchemyUnitOfWork, uuid: str) -> BalanceSheetSnapshotRead:
        m = uow.balance_sheet_snapshot_repository.find_one(uuid=uuid, is_deleted=False)
        if not m:
            raise NotFoundError("Saved balance sheet not found")
        m.is_deleted = True
        uow.balance_sheet_snapshot_repository.save(model=m, commit=False)
        return read(m, Currency(m.input_currency))
