"""Keeping the driver's phone position on a trip stop as proof of the visit."""
from datetime import datetime
from typing import Optional

from geoalchemy2.elements import WKTElement
from shapely import wkt as shapely_wkt
from shapely.geometry import Point

from app.dto.location import DeviceLocation
from app.utils.geom_utils import lat_lon_to_wkt


def record_driver_location(trip_stop, location: Optional[DeviceLocation]) -> None:
    """Store `location` on the stop; a missing fix leaves the stop as it was."""
    if location is None:
        return
    trip_stop.driver_coordinates = WKTElement(Point(location.lon, location.lat).wkt, srid=4326)
    trip_stop.driver_accuracy_m = location.accuracy_m
    trip_stop.driver_located_at = location.recorded_at or datetime.utcnow()


def device_location_from_lat_lon(coords: Optional[str]) -> Optional[DeviceLocation]:
    """A fix from a bare "lat,lon" string, as app versions without
    `device_location` send it: no accuracy, and taken now."""
    if not coords:
        return None
    point = shapely_wkt.loads(lat_lon_to_wkt(coords))
    return DeviceLocation(lat=point.y, lon=point.x)
