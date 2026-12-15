"""The map query toolbar's evaluator: fields, operators, and AND/OR precedence.

The one rule worth pinning hard is precedence: AND binds tighter than OR, so
X AND Y OR Z is (X AND Y) OR Z. A flat left-to-right fold would silently give
X AND (Y OR Z) and the dispatcher would never know their query lied.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.domains.customer.query import count_customers_in_service_area, run_customer_query
from app.dto.customer_query import CustomerQuery, ServiceAreaCustomerCount
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError


def _customer(uuid, company="Shop", name="Person", category="cafe", tags=(), coordinates="POINT"):
    return SimpleNamespace(
        uuid=uuid, company_name=company, full_name=name,
        category=category, tags=list(tags),
        # a truthy placeholder stands in for the geometry column; None = no pin
        coordinates=coordinates,
    )


def _uow(pool, balances=None, areas=None, area_members=None, queryable_pool=None):
    """areas: {ref: area}; area_members: {area_uuid: [customer uuids inside]}.
    queryable_pool defaults to the same pool — the coordinate-optional list pool."""
    uow = MagicMock()
    uow.customer_repository.fetch_mappable_customers.return_value = pool
    uow.customer_repository.fetch_queryable_customers.return_value = (
        pool if queryable_pool is None else queryable_pool
    )
    uow.customer_repository.fetch_outstanding_balances.side_effect = (
        lambda customer_uuids, currency: (balances or {}).get(currency, {})
    )
    areas = areas or {}
    uow.service_area_repository.find_one.side_effect = (
        lambda **kw: areas.get(kw.get("uuid"))
    )
    uow.service_area_repository.find_all.side_effect = lambda **kw: list(areas.values())
    uow.customer_repository.fetch_uuids_within_geometry.side_effect = (
        lambda geometry: (area_members or {}).get(geometry, [])
    )
    return uow


def _run(uow, rows):
    return [c.uuid for c in run_customer_query(uow, CustomerQuery(rows=rows))]


POOL = [
    _customer("c1", company="Aleppo Nuts", category="roastery", tags=["vip"]),
    _customer("c2", company="Damas Cafe", category="cafe", tags=["region:malki"]),
    _customer("c3", company="Mazzeh Sweets", category="cafe", tags=["vip", "region:malki"]),
]


def test_and_binds_tighter_than_or():
    """category=cafe AND tag=vip OR company=Aleppo Nuts → (c3) ∪ (c1), NOT
    cafe AND (vip OR aleppo) which would drop c1."""
    rows = [
        {"field": "category", "op": "EQUAL", "value": "cafe"},
        {"field": "tags", "op": "EQUAL", "value": "vip", "connector": "AND"},
        {"field": "name", "op": "EQUAL", "value": "Aleppo Nuts", "connector": "OR"},
    ]
    assert _run(_uow(POOL), rows) == ["c1", "c3"]


def test_name_matches_either_spelling_of_identity():
    pool = [_customer("c1", company="Aleppo Nuts", name="Abu Karim")]
    assert _run(_uow(pool), [{"field": "name", "op": "EQUAL", "value": "abu karim"}]) == ["c1"]
    assert _run(_uow(pool), [{"field": "name", "op": "CONTAINS", "value": "nuts"}]) == ["c1"]
    assert _run(_uow(pool), [{"field": "name", "op": "NOT_EQUAL", "value": "Aleppo Nuts"}]) == []


def test_uuid_is_in():
    rows = [{"field": "uuid", "op": "IS_IN", "value": "c1, c3"}]
    assert _run(_uow(POOL), rows) == ["c1", "c3"]


def test_debt_operators_and_equal_tolerance():
    # single-currency case: SYP threshold over SYP debt (USD balances all 0, so
    # the converter short-circuits and no rate is consulted)
    balances = {"SYP": {"c1": 150.0, "c2": 49.999, "c3": 50.0}}
    uow = _uow(POOL, balances=balances)
    assert _run(uow, [{"field": "debt", "op": "LARGER_THAN", "amount": 100}]) == ["c1"]
    assert _run(uow, [{"field": "debt", "op": "SMALLER_THAN", "amount": 50}]) == ["c2"]
    # money equality is a rounding question: 49.999 counts as 50
    assert _run(uow, [{"field": "debt", "op": "EQUAL", "amount": 50}]) == ["c2", "c3"]


def test_debt_is_the_whole_balance_converted_into_the_chosen_currency():
    """The row's currency is the one to convert INTO: a customer who owes only
    USD is caught by a SYP threshold once the dollars are converted, and a
    customer's USD + SYP debts are summed in the target currency."""
    from unittest.mock import patch

    # c1 owes only USD, c2 owes only SYP, c3 owes both
    balances = {
        "USD": {"c1": 10.0, "c3": 5.0},
        "SYP": {"c2": 3000.0, "c3": 2000.0},
    }
    uow = _uow(POOL, balances=balances)

    class _FakeConverter:
        # 1 USD = 1000 SYP
        def __init__(self, uow, target):
            self.target = target

        def convert(self, amount, source, on):
            if amount == 0:
                return 0.0
            if source == self.target.value:
                return float(amount)
            if source == "USD" and self.target.value == "SYP":
                return float(amount) * 1000
            if source == "SYP" and self.target.value == "USD":
                return float(amount) / 1000
            return None

    with patch("app.domains.customer.query.CurrencyConverter", _FakeConverter):
        # target SYP: c1=10USD→10000, c2=3000, c3=5000+2000=7000
        got = _run(uow, [{"field": "debt", "op": "LARGER_THAN", "amount": 6000, "currency": "SYP"}])
        assert got == ["c1", "c3"]  # the USD-only debtor is caught by a SYP threshold
        # target USD: c1=10, c2=3000SYP→3, c3=5+2=7
        got = _run(uow, [{"field": "debt", "op": "LARGER_THAN", "amount": 6, "currency": "USD"}])
        assert got == ["c1", "c3"]


def test_a_customer_whose_debt_cannot_be_converted_is_excluded():
    """No rate → unknown, never a guessed number: the customer drops out of the
    result rather than being compared on a wrong total."""
    from unittest.mock import patch

    balances = {"USD": {"c1": 10.0}, "SYP": {}}
    uow = _uow(POOL, balances=balances)

    class _NoRateConverter:
        def __init__(self, uow, target):
            self.target = target

        def convert(self, amount, source, on):
            if amount == 0:
                return 0.0
            if source == self.target.value:
                return float(amount)
            return None  # cross-currency rate unavailable

    with patch("app.domains.customer.query.CurrencyConverter", _NoRateConverter):
        # c1's USD debt cannot be stated in SYP → excluded despite owing plenty
        assert _run(uow, [{"field": "debt", "op": "LARGER_THAN", "amount": 1, "currency": "SYP"}]) == []


def test_service_area_inside_outside_and_any_of():
    area_a = SimpleNamespace(uuid="a1", name="Malki", geometry="geom-a")
    area_b = SimpleNamespace(uuid="a2", name="Mazzeh", geometry="geom-b")
    uow = _uow(
        POOL,
        areas={"a1": area_a, "a2": area_b},
        area_members={"geom-a": ["c2"], "geom-b": ["c3"]},
    )
    assert _run(uow, [{"field": "service_area", "op": "EQUAL", "value": "a1"}]) == ["c2"]
    assert _run(uow, [{"field": "service_area", "op": "NOT_EQUAL", "value": "a1"}]) == ["c1", "c3"]
    assert _run(uow, [{"field": "service_area", "op": "IS_IN", "value": ["a1", "a2"]}]) == ["c2", "c3"]


def test_service_area_not_equal_ignores_location_less_customers():
    """A customer with no pin is neither inside nor outside an area — so
    NOT_EQUAL must not sweep them in as 'outside'. Only positionable customers
    (those with coordinates) are placed; the rest match no service-area op."""
    area = SimpleNamespace(uuid="a1", name="Downtown", geometry="geom-a")
    pool = [
        _customer("inside1", coordinates="POINT"),   # pinned, inside Downtown
        _customer("outside1", coordinates="POINT"),  # pinned, outside Downtown
        _customer("nowhere1", coordinates=None),     # no location at all
    ]
    uow = _uow(pool, areas={"a1": area}, area_members={"geom-a": ["inside1"]})
    # NOT_EQUAL returns only the pinned-and-outside customer, never the
    # location-less one
    assert _run(uow, [{"field": "service_area", "op": "NOT_EQUAL", "value": "a1"}]) == ["outside1"]
    # EQUAL is unchanged: only the one actually inside
    assert _run(uow, [{"field": "service_area", "op": "EQUAL", "value": "a1"}]) == ["inside1"]


def test_unknown_service_area_is_refused_not_empty():
    with pytest.raises(BadRequestError):
        _run(_uow(POOL), [{"field": "service_area", "op": "EQUAL", "value": "nowhere"}])


def test_ops_are_validated_per_field():
    with pytest.raises(Exception):  # pydantic ValidationError
        CustomerQuery(rows=[{"field": "tags", "op": "CONTAINS", "value": "vip"}])
    with pytest.raises(Exception):
        CustomerQuery(rows=[{"field": "debt", "op": "IS_IN", "value": "5"}])


def test_a_missing_value_is_refused_not_stringified():
    """value is Optional only for DEBT rows. Anywhere else a null value must
    422 — _clean_values would otherwise turn None into the matchable literal
    "None", and {"field":"name","op":"NOT_EQUAL"} would silently return
    every customer."""
    with pytest.raises(Exception):
        CustomerQuery(rows=[{"field": "name", "op": "NOT_EQUAL"}])
    with pytest.raises(Exception):
        CustomerQuery(rows=[{"field": "tags", "op": "EQUAL", "value": None}])


def test_the_query_endpoint_checks_as_a_read_not_a_create():
    """POST /customer/query only reads, but the ACL chokepoint maps POST to
    'create' — which would lock out every read-only role (accountant can LIST
    customers but could not QUERY them). The endpoint must be in the
    read-shaped set, and the chokepoint must consult it for BOTH gates (the
    tenant feature cap and the per-user grant)."""
    import inspect

    import app as app_pkg
    from app.entrypoint.routes.common.permissions import READ_SHAPED_POST_ENDPOINTS

    assert "customer.query_customers" in READ_SHAPED_POST_ENDPOINTS
    src = inspect.getsource(app_pkg)
    marker = "READ_SHAPED_POST_ENDPOINTS else request.method"
    assert marker in src
    block = src.split(marker, 1)[1]
    # both gates run on the effective method — a raw request.method in either
    # endpoint_allowed call would re-open the 403
    gates = block.split("missing endpoint permission")[0]
    assert gates.count("effective_method") == 2
    assert "endpoint_allowed(\n            g.account_perms, request.blueprint, request.method" not in src


def test_the_list_surface_queries_customers_without_coordinates():
    """The map pins locations, so it queries the mappable pool; the list shows
    everyone, so require_coordinates=False draws from the coordinate-optional
    pool. The flag chooses the repo method."""
    mappable = [_customer("m1", company="Has Coords")]
    everyone = mappable + [_customer("n1", company="No Coords")]
    uow = _uow(mappable, queryable_pool=everyone)

    # map surface (default True) sees only the mappable pool
    got = run_customer_query(uow, CustomerQuery(rows=[{"field": "name", "op": "CONTAINS", "value": "coords"}]))
    assert [c.uuid for c in got] == ["m1"]

    # list surface reaches the location-less customer too
    got = run_customer_query(
        uow,
        CustomerQuery(require_coordinates=False, rows=[{"field": "name", "op": "CONTAINS", "value": "coords"}]),
    )
    assert sorted(c.uuid for c in got) == ["m1", "n1"]


def test_typed_tag_value_converges_like_the_strategy_builder():
    """A retyped catalog label must land on the machine tag the same way the
    routing-strategy builder converges it — same canonicalizer, same result."""
    from app.dto.routing_strategy import canonical_tag_value

    row = CustomerQuery(rows=[{"field": "tags", "op": "EQUAL", "value": " VIP "}]).rows[0]
    assert row.value == canonical_tag_value("VIP")


AREA = SimpleNamespace(uuid="a1", name="Malki", geometry="geom-a")
VIP_ROW = {"field": "tags", "op": "EQUAL", "value": "vip"}


def _area_count(uow, rows=None):
    # the body as the client sends it: the query arrives as JSON, not a model
    request = ServiceAreaCustomerCount(
        service_area_uuid="a1",
        query={"rows": rows} if rows else None,
    )
    return count_customers_in_service_area(uow, request)


def test_area_count_without_a_query_is_every_customer_inside():
    uow = _uow(POOL, areas={"a1": AREA}, area_members={"geom-a": ["c2", "c3"]})
    assert _area_count(uow) == 2, "both customers inside Malki should count"


def test_area_count_with_a_query_counts_only_matches_inside():
    # c1 and c3 are vip, but only c3 is inside Malki
    uow = _uow(POOL, areas={"a1": AREA}, area_members={"geom-a": ["c2", "c3"]})
    assert _area_count(uow, [VIP_ROW]) == 1, "only the vip customer inside Malki should count"


def test_area_count_for_an_unknown_area_is_not_found():
    with pytest.raises(NotFoundError):
        _area_count(_uow(POOL), [VIP_ROW])


def test_the_area_count_endpoint_checks_as_a_read_not_a_create():
    """Like the query itself, the count only reads, so read-only roles must
    reach it through the read-shaped POST set."""
    from app.entrypoint.routes.common.permissions import READ_SHAPED_POST_ENDPOINTS

    assert "customer.count_query_in_service_area" in READ_SHAPED_POST_ENDPOINTS
