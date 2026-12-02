"""Storing the driver's phone fix on a trip stop."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from shapely import wkt as shapely_wkt

from app.domains.trip_stop.driver_location import device_location_from_lat_lon, record_driver_location
from app.dto.location import DeviceLocation

FIX_AT = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)


def blank_stop():
    return SimpleNamespace(driver_coordinates=None, driver_accuracy_m=None, driver_located_at=None)


def test_a_fix_is_stored_as_a_lon_lat_point_with_its_accuracy_and_time():
    trip_stop = blank_stop()
    record_driver_location(trip_stop, DeviceLocation(lat=33.51, lon=36.29, accuracy_m=12.5, recorded_at=FIX_AT))
    point = shapely_wkt.loads(trip_stop.driver_coordinates.data)
    assert (point.x, point.y, trip_stop.driver_coordinates.srid) == (36.29, 33.51, 4326)
    assert trip_stop.driver_accuracy_m == 12.5
    assert trip_stop.driver_located_at == FIX_AT.replace(tzinfo=None)


def test_a_fix_without_a_time_is_stamped_with_the_server_clock():
    trip_stop = blank_stop()
    before = datetime.utcnow()
    record_driver_location(trip_stop, DeviceLocation(lat=33.5, lon=36.3))
    assert before <= trip_stop.driver_located_at <= datetime.utcnow()


def test_no_fix_leaves_the_stop_untouched():
    trip_stop = blank_stop()
    record_driver_location(trip_stop, None)
    assert trip_stop == blank_stop()


def test_a_bare_lat_lon_string_from_an_older_app_becomes_a_fix():
    assert device_location_from_lat_lon("33.510000,36.290000") == DeviceLocation(lat=33.51, lon=36.29)


@pytest.mark.parametrize("coords", [None, ""])
def test_no_lat_lon_string_gives_no_fix(coords):
    assert device_location_from_lat_lon(coords) is None


@pytest.mark.parametrize("field, value", [("lat", 91), ("lon", -181), ("accuracy_m", -1)])
def test_an_impossible_fix_is_rejected(field, value):
    with pytest.raises(ValidationError):
        DeviceLocation(**{"lat": 33.5, "lon": 36.3, field: value})
