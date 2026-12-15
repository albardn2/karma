"""Evaluates the customer map's query toolbar (dto/customer_query).

The pool is mappable customers only — the results draw as pins. Rows become
sets of customer uuids and combine with SQL precedence: consecutive AND rows
intersect into a group, OR starts a new group, and the groups union. Tag and
category rows reuse the routing strategies' matchers so "has this tag" means
the same thing in both builders; service-area containment runs in PostGIS.

DEBT is a customer's WHOLE outstanding balance, not one currency's slice: the
row's currency is the one to convert INTO, and every currency the customer
owes is restated at today's rate (CurrencyConverter) and summed before the
threshold compares. So "debt > 1,000,000 SYP" also catches a USD-only debtor
whose dollars are worth more than that once converted. (This differs from the
routing strategies' per-currency debt filter, which stays per-currency by
design — a route is worked in one currency's terms.)
"""
import functools
import operator
from datetime import datetime, timedelta
from typing import List

from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.exchange_rate.converter import CurrencyConverter
from app.domains.trip.priority_router import (
    _norm,
    category_filter_matches,
    last_effective_stop_passes,
    tag_filter_matches,
)
from app.dto.common_enums import Currency
from app.dto.customer_query import (
    CustomerQuery,
    QueryConnector,
    QueryField,
    QueryRow,
    ServiceAreaCustomerCount,
    iter_leaves,
)
from app.dto.routing_strategy import CategoryFilterOp, TagFilterOp
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError

# the currencies a customer's debt can be denominated in — both are converted
# into the row's chosen currency and summed
_DEBT_CURRENCIES = ("USD", "SYP")

# money equality is a rounding question, not a bit-for-bit one — the same
# tolerance the invoices use for "paid in full"
_DEBT_EPSILON = 0.005


def _name_matches(customer, op: str, value) -> bool:
    """One row matches BOTH spellings of identity: a customer is found whether
    the dispatcher remembers the person or the shop."""
    names = [n for n in (_norm(customer.full_name or ""), _norm(customer.company_name or "")) if n]
    if op == "EQUAL":
        return _norm(value) in names
    if op == "NOT_EQUAL":
        return _norm(value) not in names
    if op == "IS_IN":
        wanted = {_norm(v) for v in value}
        return any(n in wanted for n in names)
    if op == "CONTAINS":
        needle = _norm(value)
        return any(needle in n for n in names)
    raise BadRequestError(f"Unknown name op '{op}'")


def _uuid_matches(customer, op: str, value) -> bool:
    current = _norm(customer.uuid)
    if op == "EQUAL":
        return current == _norm(value)
    if op == "NOT_EQUAL":
        return current != _norm(value)
    if op == "IS_IN":
        return current in {_norm(v) for v in value}
    raise BadRequestError(f"Unknown uuid op '{op}'")


def _resolve_service_area(uow: SqlAlchemyUnitOfWork, ref: str):
    """A row's area value may be the uuid (what the toolbar's picker sends) or
    a typed name; names match case-insensitively like everywhere else."""
    area = uow.service_area_repository.find_one(uuid=ref, is_deleted=False)
    if area:
        return area
    for candidate in uow.service_area_repository.find_all(is_deleted=False):
        if _norm(candidate.name) == _norm(ref):
            return candidate
    raise BadRequestError(f"Unknown service area '{ref}'")


def run_customer_query(uow: SqlAlchemyUnitOfWork, query: CustomerQuery) -> List:
    pool = (
        uow.customer_repository.fetch_mappable_customers()
        if query.require_coordinates
        else uow.customer_repository.fetch_queryable_customers()
    )
    by_uuid = {c.uuid: c for c in pool}
    all_uuids = set(by_uuid)

    # shared lookups, each computed once however many rows need it.
    # Debt: pull EVERY currency's raw balance (a converted total needs them
    # all), then convert per row into that row's chosen currency. One converter
    # per target currency caches its day's rate across all customers.
    leaves = list(iter_leaves(query.expression))
    uses_debt = any(row.field == QueryField.DEBT for row in leaves)
    raw_balances: dict = {}
    converters: dict = {}
    # ONE clock for the whole request, and naive to match the column: a request
    # straddling midnight must not convert debt at one day's rate while
    # measuring recency against the next. Naive because last_effective_stop is
    # a DateTime with no timezone — an aware `now` raises at comparison time.
    now = datetime.utcnow()
    today = now.date()
    if uses_debt:
        raw_balances = {
            currency: uow.customer_repository.fetch_outstanding_balances(
                customer_uuids=list(all_uuids), currency=currency
            )
            for currency in _DEBT_CURRENCIES
        }
        converters = {
            row.currency: CurrencyConverter(uow, row.currency)
            for row in leaves
            if row.field == QueryField.DEBT
        }

    def converted_total_debt(customer_uuid: str, target: Currency):
        """A customer's whole debt restated in `target`, or None if any
        non-zero component has no rate to convert by — unknown, never a guess,
        so such a customer is excluded rather than compared on a wrong number."""
        conv = converters[target]
        total = 0.0
        for source in _DEBT_CURRENCIES:
            owed = float(raw_balances[source].get(customer_uuid, 0) or 0)
            restated = conv.convert(owed, source, today)
            if restated is None:
                return None
            total += restated
        return total
    # customers we can actually place on the map. On the map pool this is
    # everyone; on the list pool it is a subset, and a service-area row must
    # not pretend to know where a location-less customer is (see below).
    positionable = {u for u, c in by_uuid.items() if c.coordinates is not None}

    area_members: dict = {}
    for row in leaves:
        if row.field != QueryField.SERVICE_AREA:
            continue
        for ref in row.value if isinstance(row.value, list) else [row.value]:
            if ref not in area_members:
                area = _resolve_service_area(uow, ref)
                area_members[ref] = set(
                    uow.customer_repository.fetch_uuids_within_geometry(area.geometry)
                )

    def _compute_row_set(row: QueryRow) -> set:
        if row.field == QueryField.TAGS:
            op = TagFilterOp(row.op)
            return {u for u, c in by_uuid.items() if tag_filter_matches(c.tags, op, row.value)}
        if row.field == QueryField.CATEGORY:
            op = CategoryFilterOp(row.op)
            return {u for u, c in by_uuid.items() if category_filter_matches(c.category, op, row.value)}
        if row.field == QueryField.NAME:
            return {u for u, c in by_uuid.items() if _name_matches(c, row.op, row.value)}
        if row.field == QueryField.UUID:
            return {u for u, c in by_uuid.items() if _uuid_matches(c, row.op, row.value)}
        if row.field == QueryField.DEBT:
            out = set()
            for u in all_uuids:
                debt = converted_total_debt(u, row.currency)
                if debt is None:
                    continue  # unconvertible — cannot assert it meets the threshold
                if row.op == "LARGER_THAN" and debt > row.amount:
                    out.add(u)
                elif row.op == "SMALLER_THAN" and debt < row.amount:
                    out.add(u)
                elif row.op == "EQUAL" and abs(debt - row.amount) < _DEBT_EPSILON:
                    out.add(u)
            return out
        if row.field == QueryField.SERVICE_AREA:
            refs = row.value if isinstance(row.value, list) else [row.value]
            inside = set().union(*(area_members[r] for r in refs)) & all_uuids
            # EQUAL and IS_IN both mean "inside" (one area vs any of several);
            # NOT_EQUAL means "outside it" — but only among customers we can
            # actually place: a location-less customer is neither inside nor
            # outside, so subtract `inside` from the positionable set, not the
            # whole pool, or they'd all read as "outside" every area.
            return positionable - inside if row.op == "NOT_EQUAL" else inside
        if row.field == QueryField.LAST_EFFECTIVE_VISIT:
            if row.op == "NEVER":
                return {u for u, c in by_uuid.items() if c.last_effective_stop is None}
            if row.op == "EVER":
                return {u for u, c in by_uuid.items() if c.last_effective_stop is not None}
            if row.op == "OLDER_THAN_DAYS":
                # the router's own predicate, so the map is a truthful preview
                # of who a routing strategy would pick — including its rule that
                # a NEVER-visited customer always passes
                return {
                    u for u, c in by_uuid.items()
                    if last_effective_stop_passes(c.last_effective_stop, row.days, now)
                }
            if row.op == "WITHIN_DAYS":
                # spelled out rather than `not last_effective_stop_passes(...)`:
                # that negation is exact today, but it would tie this filter's
                # NULL rule to a routing decision. Never-visited FAILS here —
                # "visited in the last 7 days" is simply false of someone who
                # has never been visited. The two ops partition the pool.
                cutoff = now - timedelta(days=row.days)
                return {
                    u for u, c in by_uuid.items()
                    if c.last_effective_stop is not None and c.last_effective_stop > cutoff
                }
            raise BadRequestError(f"Unknown last_effective_visit op '{row.op}'")
        raise BadRequestError(f"Unknown query field '{row.field}'")

    # Leaf sets are CONTEXT-FREE: every one is computed from the same global
    # pool, never from its enclosing group. So identical leaves in different
    # branches are the same set, and grouping can never reach a result its
    # DNF-flattened equivalent could not. That is what licenses this memo —
    # and it matters, because grouping actively invites repeating a leaf, and
    # DEBT costs a converted balance per customer every time it runs. (Service
    # areas were already deduplicated by ref in the prescan above.)
    memo: dict = {}

    def row_set(row: QueryRow) -> set:
        value = tuple(sorted(row.value)) if isinstance(row.value, list) else row.value
        key = (row.field, row.op, value, row.amount, row.currency, row.days)
        if key not in memo:
            memo[key] = _compute_row_set(row)
        return memo[key]

    def evaluate(node) -> set:
        if isinstance(node, QueryRow):
            return row_set(node)
        sets = [evaluate(child) for child in node.children]
        if node.op == QueryConnector.OR:
            return set().union(*sets)
        return functools.reduce(operator.and_, sets)

    # `children` has min_length 1, so neither reduce nor union ever sees an
    # empty sequence — an empty group cannot exist, which matters because an
    # empty AND is the identity (it would match everyone).
    result = evaluate(query.expression)
    return sorted(
        (by_uuid[u] for u in result),
        key=lambda c: (_norm(c.company_name or ""), c.uuid),
    )


def count_customers_in_service_area(
    uow: SqlAlchemyUnitOfWork, request: ServiceAreaCustomerCount
) -> int:
    """Customers inside the area, by the same PostGIS containment a
    service-area query row uses, narrowed to the query's matches when one is
    given."""
    area = uow.service_area_repository.find_one(uuid=request.service_area_uuid, is_deleted=False)
    if area is None:
        raise NotFoundError(f"Service area {request.service_area_uuid} not found")
    inside = set(uow.customer_repository.fetch_uuids_within_geometry(area.geometry))
    if request.query is None:
        return len(inside)
    return sum(1 for customer in run_customer_query(uow, request.query) if customer.uuid in inside)
