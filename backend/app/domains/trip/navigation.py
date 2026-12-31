"""The road from the driver to the stop they are heading to.

The trip's stored path is drawn once, at a re-sort, from wherever the driver was
then. A driving view needs the road from where the van is now, and needs it again
after a wrong turn, so this asks the router for that single leg.
"""
from typing import Tuple

import requests

from app.domains.trip.saleman_router import SalesmanRouterMixin
from app.domains.trip.stop_resort import LEG_TIMEOUT_SECONDS, _lonlat
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError

LonLat = Tuple[float, float]


def stop_lonlat(workflow_exe, task_execution_uuid: str) -> LonLat:
    """(lon, lat) of the trip stop worked by this task execution."""
    stop = next(
        (s for trip in workflow_exe.trips for s in trip.stops
         if s.task_execution_uuid == task_execution_uuid),
        None,
    )
    if stop is None:
        raise NotFoundError("Stop not found on this trip")
    point = _lonlat(stop)
    if point is None:
        raise BadRequestError("This stop has no saved location")
    return point


def road_leg(start: LonLat, end: LonLat) -> dict:
    """Road geometry, length and driving time between two (lon, lat) points.

    When the router does not answer, the path is empty rather than the straight
    segment the trip map accepts: a driver following the line would take it for
    a road. The app then shows the straight-line distance and says so.
    """
    try:
        response = requests.get(
            f"{SalesmanRouterMixin.OSRM_BASE}/route/v1/driving/"
            f"{start[0]:.6f},{start[1]:.6f};{end[0]:.6f},{end[1]:.6f}",
            params={"overview": "full", "geometries": "geojson",
                    "steps": "false", "alternatives": "false"},
            timeout=LEG_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        route = response.json()["routes"][0]
        return {
            "path": [[lat, lon] for lon, lat in route["geometry"]["coordinates"]],
            "distance_m": route["distance"],
            "duration_s": route["duration"],
        }
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        return {"path": [], "distance_m": None, "duration_s": None}
