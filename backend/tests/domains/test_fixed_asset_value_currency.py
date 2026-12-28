"""Fixed asset value floor and currency.

- current_value is straight-line depreciation; once years * rate passed 100% it
  went negative (a 20%/year asset bought 6 years ago was worth -20% of its price).
  It now stops at zero.
- An asset now carries a currency (USD or SYP): copied from the purchase order
  item it was bought on, required when entered by hand.
"""
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app.domains.fixed_asset.domain import FixedAssetDomain
from app.dto.fixed_asset import FixedAssetCreate, FixedAssetUpdate
from app.entrypoint.routes.common.errors import BadRequestError
from models.common import FixedAsset, Material, PurchaseOrderItem


def _asset(rate, years_ago, price=1000.0, quantity=2.0):
    return FixedAsset(
        uuid="fa-1", name="Forklift", annual_depreciation_rate=rate,
        purchase_date=datetime.utcnow() - timedelta(days=365.25 * years_ago),
        price_per_unit=price, quantity=quantity, currency="USD",
        material=Material(uuid="mat-1", name="forklift", measure_unit="unit"),
    )


def test_value_depreciates_normally_before_reaching_zero():
    assert _asset(rate=10, years_ago=2).current_value == pytest.approx(1600.0, rel=1e-3)


def test_value_is_zero_once_fully_depreciated():
    # current_value counts whole days, so "5 years" lands a fraction of a day short
    assert _asset(rate=20, years_ago=5.01).current_value == 0.0


def test_value_never_goes_below_zero():
    assert _asset(rate=20, years_ago=6).current_value == 0.0
    assert _asset(rate=100, years_ago=10).current_value == 0.0


# --- DTO validation ---------------------------------------------------------

def test_negative_inputs_are_rejected():
    base = dict(name="x", material_uuid="mat-1", currency="USD")
    with pytest.raises(ValidationError):
        FixedAssetCreate(**base, annual_depreciation_rate=-5, quantity=1, price_per_unit=10)
    with pytest.raises(ValidationError):
        FixedAssetCreate(**base, annual_depreciation_rate=5, quantity=1, price_per_unit=-10)
    with pytest.raises(ValidationError):
        FixedAssetUpdate(annual_depreciation_rate=-1)


def test_only_usd_or_syp_is_accepted():
    with pytest.raises(ValidationError):
        FixedAssetCreate(name="x", material_uuid="mat-1", annual_depreciation_rate=5,
                         quantity=1, price_per_unit=10, currency="EUR")
    assert FixedAssetUpdate(currency="SYP").currency.value == "SYP"


# --- create -----------------------------------------------------------------

def _uow(poi=None):
    uow = MagicMock()
    uow.material_repository.find_one.return_value = Material(uuid="mat-1", name="forklift", measure_unit="unit")
    uow.purchase_order_item_repository.find_one.return_value = poi
    saved = {}

    def save(model, commit):
        # stand in for the flush: column defaults and the material relationship
        model.uuid, model.created_at, model.is_deleted = "fa-1", datetime(2026, 1, 1), False
        model.material = uow.material_repository.find_one.return_value
        saved["fa"] = model

    uow.fixed_asset_repository.save.side_effect = save
    return uow, saved


def _manual(**overrides):
    payload = dict(name="Forklift", material_uuid="mat-1", annual_depreciation_rate=10,
                   purchase_date="2026-01-01", quantity=1, price_per_unit=5_000_000)
    payload.update(overrides)
    return FixedAssetCreate(**payload)


def test_manual_asset_stores_its_currency():
    uow, saved = _uow()
    result = FixedAssetDomain.create_fixed_asset(uow, _manual(currency="SYP"))
    assert saved["fa"].currency == "SYP"
    assert result.currency == "SYP"


def test_manual_asset_without_currency_is_refused():
    uow, _ = _uow()
    with pytest.raises(BadRequestError):
        FixedAssetDomain.create_fixed_asset(uow, _manual())


def _poi(currency):
    return PurchaseOrderItem(
        uuid="poi-1", material_uuid="mat-1", quantity=1.0, price_per_unit=1200.0,
        currency=currency, unit="unit", is_deleted=False,
    )


def test_asset_from_purchase_order_item_takes_its_currency():
    uow, saved = _uow(poi=_poi("SYP"))
    payload = FixedAssetCreate(name="Truck", annual_depreciation_rate=10,
                               purchase_date="2026-01-01", purchase_order_item_uuid="poi-1")
    FixedAssetDomain.create_fixed_asset(uow, payload)
    assert saved["fa"].currency == "SYP"


def test_currency_that_contradicts_the_purchase_order_item_is_refused():
    uow, _ = _uow(poi=_poi("USD"))
    payload = FixedAssetCreate(name="Truck", annual_depreciation_rate=10, currency="SYP",
                               purchase_date="2026-01-01", purchase_order_item_uuid="poi-1")
    with pytest.raises(BadRequestError):
        FixedAssetDomain.create_fixed_asset(uow, payload)


# --- optional links ----------------------------------------------------------
# An asset entered by hand need not be a material or come from a purchase order.

def test_manual_asset_without_material_or_purchase_order_is_created():
    uow, saved = _uow()
    uow.material_repository.find_one.return_value = None
    payload = FixedAssetCreate(name="Factory Machinery", annual_depreciation_rate=10,
                               purchase_date="2026-12-28", quantity=1, price_per_unit=33500,
                               currency="USD")
    result = FixedAssetDomain.create_fixed_asset(uow, payload)
    assert saved["fa"].material_uuid is None
    assert saved["fa"].purchase_order_item_uuid is None
    assert result.unit is None
    assert result.total_price == 33500


def test_material_without_a_measure_unit_reads_as_no_unit():
    # The reported 422: the material had no measure_unit and the response required one.
    uow, _ = _uow()
    uow.material_repository.find_one.return_value = Material(uuid="mat-1", name="machine", measure_unit=None)
    result = FixedAssetDomain.create_fixed_asset(uow, _manual(currency="USD"))
    assert result.material_uuid == "mat-1"
    assert result.unit is None
