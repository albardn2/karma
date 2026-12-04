"""Per-trip stop analytics: was the driver really at each stop, and how long did
each stop take.

Proof-of-visit moment: a manual stop is checked when it was added (the driver
adds it standing at the shop), a routed stop when it was completed. The
driver's position at that moment is the phone fix stored on the stop
(trip_stop.driver_coordinates) or, for stops without one (older app versions,
trips from before the fix was recorded), the trip's location ping nearest in
time.

Timestamps: task_execution times come from the API's datetime.now() and
location pings from the ingest service's UTC clock. Both are naive UTC because
the containers run in UTC.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from statistics import median
from typing import Optional

from sqlalchemy import text

from app.dto.trip_stop import MANUAL_ORIGINS, TripStopOrigin, TripStopStatus
from app.utils.time_utils import utc_iso

# distance bands between the stop and the driver at the proof-of-visit moment
AT_STOP_MAX_M = 100
NEAR_MAX_M = 300
# how far from the proof-of-visit moment a location ping may be to stand in for
# a missing phone fix
PING_WINDOW = timedelta(minutes=2)
# a driver within this distance of a routed stop counts as arrived
ARRIVAL_RADIUS_M = 50
# routed stops are created with the trip, before it starts; a stop created
# later than this after the start was added mid-trip (stops that predate the
# origin column)
MANUAL_STOP_AFTER = timedelta(minutes=2)
# a customer created this close to its stop was created at the door, with the
# phone's position as its location (stops that predate the origin column)
CREATED_AT_THE_DOOR_WITHIN = timedelta(minutes=2)

# a stop nobody worked: cancelled by skip-and-finish or a cancelled run (the
# task execution says so), or removed from the trip (the trip_stop says so; its
# task execution is skipped)
UNWORKED_STATUSES = (TripStopStatus.CANCELLED.value,)


class CheckBand(str, Enum):
    AT_STOP = "at_stop"
    NEAR = "near"
    FAR = "far"
    NO_LOCATION = "no_location"  # no usable phone fix and no ping near that moment
    PENDING = "pending"  # a routed stop not completed yet


class LocationSource(str, Enum):
    PHONE = "phone"  # the fix the app sent with the action
    TRACK = "track"  # the trip's location ping nearest in time


@dataclass(frozen=True)
class _Stop:
    uuid: str
    index: Optional[int]
    customer_name: Optional[str]
    status: str
    unworked: bool
    outcome: Optional[str]
    origin: str
    created_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]


_STOPS_SQL = text("""
    SELECT ts.uuid, ts.index, COALESCE(c.company_name, c.full_name) AS customer_name,
           COALESCE(te.status, ts.status) AS status, ts.status AS stop_status, ts.outcome, ts.origin,
           ts.created_at, te.start_time, te.end_time, c.created_at AS customer_created_at,
           MIN(ts.created_at) OVER () AS first_created_at
    FROM trip_stop ts
    LEFT JOIN task_execution te
           ON te.uuid = ts.task_execution_uuid AND te.account_uuid = :account_uuid
    LEFT JOIN customer c ON c.uuid = ts.customer_uuid AND c.account_uuid = :account_uuid
    WHERE ts.trip_uuid = :trip_uuid AND ts.account_uuid = :account_uuid
""")

_CHECK_SQL = text("""
    SELECT ts.uuid,
           ST_Distance(ts.coordinates::geography, ts.driver_coordinates::geography) AS phone_m,
           ts.driver_accuracy_m, ts.driver_located_at,
           ST_Y(ts.driver_coordinates) AS phone_lat, ST_X(ts.driver_coordinates) AS phone_lon,
           ST_Distance(ts.coordinates::geography, p.coordinates::geography) AS track_m,
           p.accuracy AS track_accuracy_m, p.recorded_at AS track_at,
           ST_Y(p.coordinates) AS track_lat, ST_X(p.coordinates) AS track_lon
    FROM trip_stop ts
    JOIN unnest(CAST(:uuids AS varchar[]), CAST(:checked_at AS timestamp[])) AS m(uuid, checked_at)
         ON m.uuid = ts.uuid
    LEFT JOIN LATERAL (
        SELECT lp.coordinates, lp.accuracy, lp.recorded_at
        FROM location_ping lp
        WHERE lp.trip_uuid = :trip_uuid AND lp.account_uuid = :account_uuid
          AND lp.recorded_at BETWEEN m.checked_at - :window AND m.checked_at + :window
        ORDER BY abs(extract(epoch FROM lp.recorded_at - m.checked_at))
        LIMIT 1
    ) p ON true
    WHERE ts.account_uuid = :account_uuid
""")

_ARRIVAL_SQL = text("""
    SELECT m.uuid, (
        SELECT min(lp.recorded_at)
        FROM location_ping lp
        WHERE lp.trip_uuid = :trip_uuid AND lp.account_uuid = :account_uuid
          AND lp.recorded_at > m.window_start AND lp.recorded_at <= m.completed_at
          AND ST_DWithin(lp.coordinates::geography, ts.coordinates::geography, :radius)
    ) AS arrived_at
    FROM unnest(CAST(:uuids AS varchar[]), CAST(:window_starts AS timestamp[]),
                CAST(:completed AS timestamp[])) AS m(uuid, window_start, completed_at)
    JOIN trip_stop ts ON ts.uuid = m.uuid AND ts.account_uuid = :account_uuid
""")


def location_checks(uow, trip) -> dict:
    """Distance between each stop and the driver at its proof-of-visit moment."""
    stops = _load_stops(uow, trip)
    measured = _measure(uow, trip, [s for s in stops if _checked_at(s) is not None])
    rows = [_check_row(s, measured.get(s.uuid)) for s in stops if not s.unworked]
    rows.sort(key=lambda r: (r["distance_m"] is None, -(r["distance_m"] or 0)))
    return {"summary": _check_summary(rows), "stops": rows}


def stop_timeline(uow, trip) -> dict:
    """Worked stops in the order they were finished, each with the time since the
    previous one finished, when the driver arrived, and when it was finished."""
    worked = sorted(
        (s for s in _load_stops(uow, trip) if s.completed_at and not s.unworked),
        key=lambda s: s.completed_at,
    )
    window_starts = _window_starts(trip, worked)
    arrivals = _arrivals(uow, trip, worked, window_starts)
    rows = [
        _timeline_row(stop, window_start, arrivals.get(stop.uuid))
        for stop, window_start in zip(worked, window_starts)
    ]
    origin = (rows[0]["arrived_at_dt"] or rows[0]["window_start_dt"]) if rows else None
    for row in rows:
        row.pop("arrived_at_dt")
        row.pop("window_start_dt")
    return {"starts_at": utc_iso(origin) if origin else None, "summary": _timeline_summary(rows), "stops": rows}


def _load_stops(uow, trip) -> list[_Stop]:
    rows = uow.session.execute(
        _STOPS_SQL, {"trip_uuid": trip.uuid, "account_uuid": uow.account_uuid}
    ).mappings().all()
    return [
        _Stop(
            uuid=r["uuid"], index=r["index"], customer_name=r["customer_name"],
            status=r["status"],
            unworked=r["status"] in UNWORKED_STATUSES or r["stop_status"] in UNWORKED_STATUSES,
            outcome=r["outcome"], origin=_origin(r, trip.start_time),
            created_at=r["created_at"], started_at=r["start_time"], completed_at=r["end_time"],
        )
        for r in rows
    ]


def _origin(row, trip_started_at: Optional[datetime]) -> str:
    """The stored origin, or for older stops the one their timestamps imply."""
    if row["origin"]:
        return row["origin"]
    customer_created = row["customer_created_at"]
    if customer_created and abs(customer_created - row["created_at"]) <= CREATED_AT_THE_DOOR_WITHIN:
        return TripStopOrigin.MANUAL_LOCATED_HERE.value
    added_after = trip_started_at or row["first_created_at"]
    if row["created_at"] - added_after <= MANUAL_STOP_AFTER:
        return TripStopOrigin.ROUTE.value
    return TripStopOrigin.MANUAL.value


def _checked_at(stop: _Stop) -> Optional[datetime]:
    if stop.origin in MANUAL_ORIGINS:
        return stop.created_at
    return stop.completed_at


def _measure(uow, trip, stops: list[_Stop]) -> dict:
    if not stops:
        return {}
    rows = uow.session.execute(_CHECK_SQL, {
        "uuids": [s.uuid for s in stops],
        "checked_at": [_checked_at(s) for s in stops],
        "window": PING_WINDOW,
        "trip_uuid": trip.uuid,
        "account_uuid": uow.account_uuid,
    }).mappings().all()
    return {r["uuid"]: r for r in rows}


def _check_row(stop: _Stop, measured) -> dict:
    checked_at = _checked_at(stop)
    row = {
        "stop_uuid": stop.uuid,
        "index": stop.index,
        "customer_name": stop.customer_name,
        "origin": stop.origin,
        "status": stop.status,
        "checked_at": utc_iso(checked_at) if checked_at else None,
        "source": None,
        "distance_m": None,
        "accuracy_m": None,
        # seconds between the fix and the proof-of-visit moment; a phone may
        # send a last-known position taken well before
        "fix_age_s": None,
        # the GPS track's distance, as a second opinion on a phone fix
        "track_distance_m": None,
        # "lat,lon" of the driver position distance_m was measured from
        "measured_from": None,
        "band": None,
    }
    if checked_at is None:
        return {**row, "band": CheckBand.PENDING.value}
    track_m = measured["track_m"] if measured else None
    row["track_distance_m"] = _round(track_m)
    # a customer located from the phone sits on the phone's own fix, so only the
    # GPS track can say whether that fix was where the driver really was
    phone_counts = stop.origin != TripStopOrigin.MANUAL_LOCATED_HERE.value
    if phone_counts and measured and measured["phone_m"] is not None:
        fixed_at = measured["driver_located_at"]
        return {**row, "source": LocationSource.PHONE.value, "distance_m": _round(measured["phone_m"]),
                "accuracy_m": _round(measured["driver_accuracy_m"]),
                "fix_age_s": _seconds(checked_at - fixed_at) if fixed_at else None,
                "measured_from": _lat_lon(measured["phone_lat"], measured["phone_lon"]),
                "band": _band(measured["phone_m"]).value}
    if track_m is not None:
        return {**row, "source": LocationSource.TRACK.value, "distance_m": _round(track_m),
                "accuracy_m": _round(measured["track_accuracy_m"]),
                "fix_age_s": _seconds(abs(checked_at - measured["track_at"])),
                "measured_from": _lat_lon(measured["track_lat"], measured["track_lon"]),
                "band": _band(track_m).value}
    return {**row, "band": CheckBand.NO_LOCATION.value}


def _band(distance_m: float) -> CheckBand:
    if distance_m <= AT_STOP_MAX_M:
        return CheckBand.AT_STOP
    if distance_m <= NEAR_MAX_M:
        return CheckBand.NEAR
    return CheckBand.FAR


def _check_summary(rows: list[dict]) -> dict:
    distances = [r["distance_m"] for r in rows if r["distance_m"] is not None]
    counts = {band.value: 0 for band in CheckBand}
    for r in rows:
        counts[r["band"]] += 1
    return {
        "checked": len(distances),
        "counts": counts,
        "median_m": _round(median(distances)) if distances else None,
        "max_m": _round(max(distances)) if distances else None,
        "thresholds": {"at_stop_max_m": AT_STOP_MAX_M, "near_max_m": NEAR_MAX_M},
    }


def _window_starts(trip, worked: list[_Stop]) -> list[datetime]:
    """Each stop's time starts when the previous stop was finished; the first
    stop's when it became current (or the trip started)."""
    starts = []
    previous_end = None
    for stop in worked:
        if previous_end is None:
            start = stop.started_at or trip.start_time or stop.created_at
        else:
            start = previous_end
        starts.append(min(start, stop.completed_at))
        previous_end = stop.completed_at
    return starts


def _arrivals(uow, trip, worked: list[_Stop], window_starts: list[datetime]) -> dict:
    """When the driver got to each stop: the first location ping within
    ARRIVAL_RADIUS_M of it since the previous stop was finished. A manual stop
    was added on the spot, so it was reached by then at the latest; drivers
    often add it only after talking to the customer, so the track's earlier
    arrival wins when there is one."""
    if not worked:
        return {}
    rows = uow.session.execute(_ARRIVAL_SQL, {
        "uuids": [s.uuid for s in worked],
        "window_starts": window_starts,
        "completed": [s.completed_at for s in worked],
        "radius": ARRIVAL_RADIUS_M,
        "trip_uuid": trip.uuid,
        "account_uuid": uow.account_uuid,
    }).mappings().all()
    tracked = {r["uuid"]: r["arrived_at"] for r in rows if r["arrived_at"]}
    arrivals = {}
    for stop, start in zip(worked, window_starts):
        candidates = [tracked.get(stop.uuid)]
        if stop.origin in MANUAL_ORIGINS:
            candidates.append(min(max(stop.created_at, start), stop.completed_at))
        known = [c for c in candidates if c is not None]
        if known:
            arrivals[stop.uuid] = min(known)
    return arrivals


def _timeline_row(stop: _Stop, window_start: datetime, arrived_at: Optional[datetime]) -> dict:
    return {
        "stop_uuid": stop.uuid,
        "index": stop.index,
        "customer_name": stop.customer_name,
        "origin": stop.origin,
        "status": stop.status,
        "outcome": stop.outcome,
        "window_start": utc_iso(window_start),
        "arrived_at": utc_iso(arrived_at) if arrived_at else None,
        "completed_at": utc_iso(stop.completed_at),
        # None when the arrival is unknown: the whole window is then unsplit
        "travel_s": _seconds(arrived_at - window_start) if arrived_at else None,
        "on_site_s": _seconds(stop.completed_at - arrived_at) if arrived_at else None,
        "total_s": _seconds(stop.completed_at - window_start),
        "window_start_dt": window_start,
        "arrived_at_dt": arrived_at,
    }


def _timeline_summary(rows: list[dict]) -> dict:
    on_site = [r["on_site_s"] for r in rows if r["on_site_s"] is not None]
    longest = max(rows, key=lambda r: r["on_site_s"] if r["on_site_s"] is not None else r["total_s"], default=None)
    return {
        "stops": len(rows),
        "with_arrival": len(on_site),
        "total_on_site_s": sum(on_site),
        "average_on_site_s": round(sum(on_site) / len(on_site)) if on_site else None,
        "median_on_site_s": round(median(on_site)) if on_site else None,
        "longest_stop_uuid": longest["stop_uuid"] if longest else None,
    }


def _lat_lon(lat: float, lon: float) -> str:
    return f"{lat:.6f},{lon:.6f}"


def _round(value) -> Optional[float]:
    return round(float(value), 1) if value is not None else None


def _seconds(delta: timedelta) -> int:
    return max(0, round(delta.total_seconds()))
