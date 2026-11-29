"""The Data Browser's query builder: identifiers come only from the allowlist,
values are always bound parameters, and the row cap cannot be raised by a client.

Statements are compiled with the PostgreSQL dialect and inspected; no database
is needed.
"""
import pytest
from sqlalchemy.dialects import postgresql

from app.domains.data_browser import config
from app.domains.data_browser.query import build_query, count_rows, effective_per_page
from app.domains.data_browser.schema import get_spec
from app.dto.data_browser import DataBrowserQuery
from app.entrypoint.routes.common.errors import BadRequestError

ACCOUNT = "acct-1"


def _build(table="customer_order", **body):
    return build_query(get_spec(table), DataBrowserQuery(**body), ACCOUNT)


def _sql(stmt) -> str:
    return str(stmt.compile(dialect=postgresql.dialect()))


def _params(stmt) -> dict:
    return stmt.compile(dialect=postgresql.dialect()).params


def _where(stmt) -> str:
    return _sql(stmt).split("WHERE", 1)[1].split("ORDER BY", 1)[0]


# ---------------------------------------------------------------- allowlist

def test_unknown_column_in_columns_is_rejected():
    with pytest.raises(BadRequestError, match="Unknown column"):
        _build(columns=["uuid", "nope"])


def test_unknown_column_in_filter_is_rejected():
    with pytest.raises(BadRequestError, match="Unknown column"):
        _build(filters=[{"column": "nope", "op": "eq", "value": 1}])


def test_unknown_column_in_sort_is_rejected():
    with pytest.raises(BadRequestError, match="Unknown column"):
        _build(sort=[{"column": "nope", "dir": "asc"}])


def test_an_identifier_injection_is_just_an_unknown_column():
    with pytest.raises(BadRequestError, match="Unknown column"):
        _build(sort=[{"column": "uuid; DROP TABLE customer_order --", "dir": "asc"}])


@pytest.mark.parametrize("col", ["password", "rfid_token", "permissions"])
def test_hidden_user_columns_cannot_be_selected_filtered_or_sorted(col):
    with pytest.raises(BadRequestError):
        _build("user", columns=[col])
    with pytest.raises(BadRequestError):
        _build("user", filters=[{"column": col, "op": "is_empty"}])
    with pytest.raises(BadRequestError):
        _build("user", sort=[{"column": col, "dir": "asc"}])


def test_unknown_operator_is_rejected():
    with pytest.raises(BadRequestError, match="not allowed"):
        _build(filters=[{"column": "uuid", "op": "regex", "value": "x"}])


def test_an_operator_is_only_allowed_on_its_type():
    # contains is a text operator; is_deleted is a bool
    with pytest.raises(BadRequestError, match="not allowed"):
        _build(filters=[{"column": "is_deleted", "op": "contains", "value": "t"}])


def test_invalid_sort_direction_is_rejected():
    with pytest.raises(Exception):
        _build(sort=[{"column": "uuid", "dir": "sideways"}])


def test_json_columns_cannot_be_filtered_or_sorted():
    spec = get_spec("trip")
    json_col = next(c.name for c in spec.columns if c.category == "json")
    with pytest.raises(BadRequestError, match="cannot be filtered"):
        _build("trip", filters=[{"column": json_col, "op": "eq", "value": "x"}])
    with pytest.raises(BadRequestError, match="cannot be sorted"):
        _build("trip", sort=[{"column": json_col, "dir": "asc"}])


# ---------------------------------------------------------------- tenant scope

def test_every_query_and_count_is_scoped_to_the_callers_account():
    built = _build()
    assert "customer_order.account_uuid = " in _where(built.select)
    assert "customer_order.account_uuid = " in _sql(built.count)
    assert ACCOUNT in _params(built.select).values()
    assert ACCOUNT in _params(built.count).values()
    assert ACCOUNT in _params(count_rows(get_spec("customer_order"), ACCOUNT)).values()


def test_no_account_means_no_query():
    with pytest.raises(BadRequestError):
        build_query(get_spec("customer_order"), DataBrowserQuery(), None)
    with pytest.raises(BadRequestError):
        count_rows(get_spec("customer_order"), "")


# ---------------------------------------------------------------- values are bound

def test_a_value_injection_stays_a_bound_parameter():
    evil = "x' OR '1'='1"
    built = _build("customer", filters=[{"column": "full_name", "op": "eq", "value": evil}])
    assert evil not in _sql(built.select)
    assert evil in _params(built.select).values()


def test_like_wildcards_in_a_value_are_escaped():
    built = _build("customer", filters=[{"column": "full_name", "op": "contains", "value": "50%_off"}])
    sql = _sql(built.select)
    assert "ESCAPE" in sql
    assert any("50/%/_off" in str(v) for v in _params(built.select).values())


# ---------------------------------------------------------------- operators

@pytest.mark.parametrize("op,value,values,fragment", [
    ("eq", "abc", None, "customer.full_name = "),
    ("ne", "abc", None, "customer.full_name != "),
    ("contains", "ab", None, "customer.full_name ILIKE '%%' || %(full_name_1)s || '%%'"),
    ("starts_with", "ab", None, "customer.full_name ILIKE %(full_name_1)s || '%%'"),
    ("in", None, ["a", "b"], "customer.full_name IN ("),
    ("is_empty", None, None, "customer.full_name IS NULL OR customer.full_name = "),
    ("is_not_empty", None, None, "customer.full_name IS NOT NULL AND customer.full_name != "),
])
def test_text_operators(op, value, values, fragment):
    built = _build("customer", filters=[{"column": "full_name", "op": op, "value": value, "values": values}])
    assert fragment in _where(built.select)


def test_not_equal_keeps_rows_without_a_value():
    built = _build("customer", filters=[{"column": "full_name", "op": "ne", "value": "abc"}])
    assert "customer.full_name IS NULL" in _where(built.select)


@pytest.mark.parametrize("op,value,values,fragment", [
    ("gt", 10, None, "payment.amount > "),
    ("lt", "10.5", None, "payment.amount < "),
    ("between", None, [1, 5], "payment.amount BETWEEN "),
    ("in", None, [1, 2, 3], "payment.amount IN ("),
    ("is_empty", None, None, "payment.amount IS NULL"),
])
def test_number_operators(op, value, values, fragment):
    built = _build("payment", filters=[{"column": "amount", "op": op, "value": value, "values": values}])
    assert fragment in _where(built.select)


def test_a_non_numeric_value_for_a_number_column_is_a_400():
    with pytest.raises(BadRequestError, match="Invalid value"):
        _build("payment", filters=[{"column": "amount", "op": "gt", "value": "lots"}])


def test_between_needs_exactly_two_values():
    with pytest.raises(BadRequestError, match="exactly 2"):
        _build("payment", filters=[{"column": "amount", "op": "between", "values": [1]}])


def test_in_list_is_capped():
    with pytest.raises(BadRequestError, match="more than"):
        _build("payment", filters=[{"column": "amount", "op": "in", "values": list(range(config.MAX_IN_VALUES + 1))}])


def test_a_date_only_value_on_a_timestamp_means_the_whole_day():
    built = _build(filters=[{"column": "created_at", "op": "eq", "value": "2026-03-01"}])
    where = _where(built.select)
    assert "customer_order.created_at >= " in where and "customer_order.created_at < " in where
    params = sorted(str(v) for v in _params(built.select).values() if "2026" in str(v))
    assert params == ["2026-03-01 00:00:00", "2026-03-02 00:00:00"]


def test_between_dates_includes_the_last_day():
    built = _build(filters=[{"column": "created_at", "op": "between", "values": ["2026-03-01", "2026-03-31"]}])
    assert "2026-04-01 00:00:00" in [str(v) for v in _params(built.select).values()]


def test_an_invalid_date_is_a_400():
    with pytest.raises(BadRequestError, match="Invalid value"):
        _build(filters=[{"column": "created_at", "op": "gt", "value": "yesterday"}])


def test_bool_filter():
    built = _build(filters=[{"column": "is_deleted", "op": "eq", "value": "false"}])
    assert "customer_order.is_deleted = " in _where(built.select)
    assert False in _params(built.select).values()


def test_filters_combine_with_and():
    built = _build("payment", filters=[
        {"column": "amount", "op": "gt", "value": 1},
        {"column": "currency", "op": "eq", "value": "USD"},
    ])
    where = _where(built.select)
    assert where.count(" AND ") >= 2  # account scope AND amount AND currency


def test_too_many_filters_is_rejected():
    with pytest.raises(BadRequestError, match="At most"):
        _build(filters=[{"column": "uuid", "op": "is_empty"}] * (config.MAX_FILTERS + 1))


# ---------------------------------------------------------------- sorting

def test_multi_column_sort_runs_in_the_database_in_order_with_a_pk_tiebreaker():
    built = _build("payment", sort=[
        {"column": "currency", "dir": "asc"},
        {"column": "amount", "dir": "desc"},
    ])
    order_by = _sql(built.select).split("ORDER BY", 1)[1]
    assert order_by.index("payment.currency ASC") < order_by.index("payment.amount DESC") < order_by.index("payment.uuid ASC")


def test_the_same_column_cannot_be_sorted_twice():
    with pytest.raises(BadRequestError, match="sorted twice"):
        _build(sort=[{"column": "uuid", "dir": "asc"}, {"column": "uuid", "dir": "desc"}])


# ---------------------------------------------------------------- row cap

def test_the_hard_row_cap_cannot_be_overridden():
    built = _build(per_page=100000)
    assert built.per_page == config.MAX_ROWS
    assert "LIMIT" in _sql(built.select)
    assert config.MAX_ROWS in _params(built.select).values()
    assert 100000 not in _params(built.select).values()
    assert effective_per_page(10**9) == config.MAX_ROWS


def test_default_page_size_and_offset():
    built = _build(page=3)
    assert built.per_page == config.DEFAULT_PER_PAGE
    assert (3 - 1) * config.DEFAULT_PER_PAGE in _params(built.select).values()


def test_columns_are_returned_in_the_requested_order():
    built = _build(columns=["notes", "uuid", "created_at"])
    assert built.columns == ["notes", "uuid", "created_at"]
    select_list = _sql(built.select).split("FROM", 1)[0]
    assert select_list.index("AS notes") < select_list.index("AS uuid") < select_list.index("AS created_at")


def test_geometry_columns_come_back_as_text():
    built = _build("customer", columns=["coordinates"])
    assert "ST_AsText(customer.coordinates)" in _sql(built.select)
