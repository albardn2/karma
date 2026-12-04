"""Rules behind the trip page's stop location checks and stop timeline.

The SQL half (distances, nearest pings, arrivals) needs PostGIS, which this suite
does not have; it was checked against a local database copy.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.domains.trip import stop_insights as si
from app.dto.trip_stop import TripStopOrigin

TRIP_START = datetime(2026, 12, 1, 6, 0)
FIRST_STOP_AT = TRIP_START - timedelta(hours=2)


def stop(origin=TripStopOrigin.ROUTE.value, created_at=FIRST_STOP_AT, started_at=None,
         completed_at=None, status="completed", uuid="s1", unworked=False):
    return si._Stop(uuid=uuid, index=0, customer_name="Shop", status=status, unworked=unworked, outcome=None,
                    origin=origin, created_at=created_at, started_at=started_at,
                    completed_at=completed_at)


def origin_row(created_at, customer_created_at=None, origin=None):
    return {"origin": origin, "created_at": created_at, "customer_created_at": customer_created_at,
            "first_created_at": FIRST_STOP_AT}


PHONE_LAT_LON = (33.51, 36.29)
TRACK_LAT_LON = (33.52, 36.3)


def measured(phone_m=None, track_m=None, located_at=None, track_at=None):
    return {"phone_m": phone_m, "driver_accuracy_m": 8.0, "driver_located_at": located_at,
            "phone_lat": PHONE_LAT_LON[0], "phone_lon": PHONE_LAT_LON[1],
            "track_m": track_m, "track_accuracy_m": 12.0, "track_at": track_at,
            "track_lat": TRACK_LAT_LON[0], "track_lon": TRACK_LAT_LON[1]}


class TestOrigin:
    def test_a_stored_origin_wins(self):
        row = origin_row(TRIP_START + timedelta(hours=3), origin=TripStopOrigin.MANUAL.value)
        assert si._origin(row, TRIP_START) == TripStopOrigin.MANUAL.value

    def test_a_stop_created_before_the_trip_started_was_routed(self):
        assert si._origin(origin_row(FIRST_STOP_AT), TRIP_START) == TripStopOrigin.ROUTE.value

    def test_a_stop_created_well_after_the_start_was_added_mid_trip(self):
        row = origin_row(TRIP_START + timedelta(hours=1))
        assert si._origin(row, TRIP_START) == TripStopOrigin.MANUAL.value

    def test_a_customer_created_with_its_stop_was_located_from_the_phone(self):
        created = TRIP_START + timedelta(hours=1)
        row = origin_row(created, customer_created_at=created - timedelta(seconds=1))
        assert si._origin(row, TRIP_START) == TripStopOrigin.MANUAL_LOCATED_HERE.value

    def test_the_first_stop_of_a_manual_trip_is_not_taken_for_a_routed_one(self):
        created = TRIP_START + timedelta(minutes=30)
        row = {**origin_row(created, customer_created_at=created), "first_created_at": created}
        assert si._origin(row, TRIP_START) == TripStopOrigin.MANUAL_LOCATED_HERE.value

    def test_without_a_trip_start_the_first_stop_is_the_reference(self):
        assert si._origin(origin_row(FIRST_STOP_AT + timedelta(minutes=1)), None) == TripStopOrigin.ROUTE.value


class TestCheckedAt:
    def test_a_routed_stop_is_checked_when_completed(self):
        done = TRIP_START + timedelta(hours=2)
        assert si._checked_at(stop(completed_at=done)) == done

    @pytest.mark.parametrize("origin", [TripStopOrigin.MANUAL.value, TripStopOrigin.MANUAL_LOCATED_HERE.value])
    def test_a_manual_stop_is_checked_when_added(self, origin):
        added = TRIP_START + timedelta(hours=1)
        assert si._checked_at(stop(origin=origin, created_at=added, completed_at=added + timedelta(minutes=9))) == added


@pytest.mark.parametrize("distance_m, band", [
    (0, si.CheckBand.AT_STOP),
    (si.AT_STOP_MAX_M, si.CheckBand.AT_STOP),
    (si.AT_STOP_MAX_M + 0.1, si.CheckBand.NEAR),
    (si.NEAR_MAX_M, si.CheckBand.NEAR),
    (si.NEAR_MAX_M + 0.1, si.CheckBand.FAR),
])
def test_distance_bands(distance_m, band):
    assert si._band(distance_m) == band


class TestCheckRow:
    DONE = TRIP_START + timedelta(hours=2)

    def test_an_unfinished_routed_stop_is_pending(self):
        row = si._check_row(stop(status="in_progress"), None)
        assert row["band"] == si.CheckBand.PENDING.value

    def test_the_phone_fix_is_used_when_there_is_one(self):
        row = si._check_row(stop(completed_at=self.DONE),
                            measured(phone_m=450, track_m=20, located_at=self.DONE - timedelta(seconds=30)))
        assert (row["source"], row["distance_m"], row["band"], row["fix_age_s"]) == (
            si.LocationSource.PHONE.value, 450.0, si.CheckBand.FAR.value, 30)
        assert row["track_distance_m"] == 20.0

    def test_the_track_stands_in_when_the_phone_sent_no_fix(self):
        row = si._check_row(stop(completed_at=self.DONE),
                            measured(track_m=150, track_at=self.DONE + timedelta(seconds=40)))
        assert (row["source"], row["band"], row["fix_age_s"]) == (
            si.LocationSource.TRACK.value, si.CheckBand.NEAR.value, 40)

    def test_a_phone_located_customer_is_checked_against_the_track_only(self):
        added = TRIP_START + timedelta(hours=1)
        row = si._check_row(stop(origin=TripStopOrigin.MANUAL_LOCATED_HERE.value, created_at=added),
                            measured(phone_m=0, track_m=900, track_at=added))
        assert (row["source"], row["band"]) == (si.LocationSource.TRACK.value, si.CheckBand.FAR.value)

    def test_no_fix_and_no_ping_means_no_location(self):
        row = si._check_row(stop(completed_at=self.DONE), measured())
        assert (row["band"], row["distance_m"], row["measured_from"]) == (si.CheckBand.NO_LOCATION.value, None, None)

    def test_a_phone_distance_is_measured_from_the_phone_fix(self):
        row = si._check_row(stop(completed_at=self.DONE), measured(phone_m=40, track_m=900))
        assert row["measured_from"] == "33.510000,36.290000"

    def test_a_track_distance_is_measured_from_the_ping(self):
        row = si._check_row(stop(completed_at=self.DONE), measured(track_m=40, track_at=self.DONE))
        assert row["measured_from"] == "33.520000,36.300000"


def test_summary_counts_every_band_and_spans_measured_distances():
    rows = [{"band": "at_stop", "distance_m": 10.0}, {"band": "far", "distance_m": 500.0},
            {"band": "near", "distance_m": 200.0}, {"band": "no_location", "distance_m": None}]
    summary = si._check_summary(rows)
    assert summary["checked"] == 3
    assert summary["counts"] == {"at_stop": 1, "near": 1, "far": 1, "no_location": 1, "pending": 0}
    assert (summary["median_m"], summary["max_m"]) == (200.0, 500.0)


class TestTimeline:
    def test_each_stop_starts_when_the_previous_one_finished(self):
        first_done = TRIP_START + timedelta(minutes=30)
        second_done = first_done + timedelta(minutes=20)
        worked = [stop(started_at=TRIP_START + timedelta(minutes=5), completed_at=first_done, uuid="a"),
                  stop(started_at=TRIP_START + timedelta(minutes=29), completed_at=second_done, uuid="b")]
        trip = SimpleNamespace(start_time=TRIP_START)
        assert si._window_starts(trip, worked) == [TRIP_START + timedelta(minutes=5), first_done]

    def test_the_first_stop_falls_back_to_the_trip_start(self):
        trip = SimpleNamespace(start_time=TRIP_START)
        assert si._window_starts(trip, [stop(completed_at=TRIP_START + timedelta(hours=1))]) == [TRIP_START]

    def test_a_window_never_starts_after_the_stop_was_finished(self):
        done = TRIP_START + timedelta(minutes=10)
        trip = SimpleNamespace(start_time=TRIP_START)
        assert si._window_starts(trip, [stop(started_at=done + timedelta(minutes=1), completed_at=done)]) == [done]

    def test_a_known_arrival_splits_travel_from_time_on_site(self):
        done = TRIP_START + timedelta(minutes=30)
        row = si._timeline_row(stop(completed_at=done), TRIP_START, TRIP_START + timedelta(minutes=12))
        assert (row["travel_s"], row["on_site_s"], row["total_s"]) == (720, 1080, 1800)

    def test_an_unknown_arrival_leaves_the_window_unsplit(self):
        done = TRIP_START + timedelta(minutes=30)
        row = si._timeline_row(stop(completed_at=done), TRIP_START, None)
        assert (row["travel_s"], row["on_site_s"], row["total_s"]) == (None, None, 1800)

    def test_summary_averages_only_stops_with_an_arrival(self):
        rows = [{"stop_uuid": "a", "on_site_s": 60, "total_s": 100},
                {"stop_uuid": "b", "on_site_s": 300, "total_s": 400},
                {"stop_uuid": "c", "on_site_s": None, "total_s": 900}]
        summary = si._timeline_summary(rows)
        assert (summary["with_arrival"], summary["total_on_site_s"], summary["average_on_site_s"]) == (2, 360, 180)
        assert summary["longest_stop_uuid"] == "c"


# --- stops nobody worked --------------------------------------------------------

def _loaded(status, stop_status):
    row = {"uuid": "s1", "index": 0, "customer_name": "Shop", "status": status, "stop_status": stop_status,
           "outcome": None, "origin": TripStopOrigin.ROUTE.value, "created_at": FIRST_STOP_AT,
           "start_time": None, "end_time": FIRST_STOP_AT, "customer_created_at": None,
           "first_created_at": FIRST_STOP_AT}
    uow = SimpleNamespace(account_uuid="acc-1", session=SimpleNamespace(
        execute=lambda *a, **k: SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: [row]))))
    return si._load_stops(uow, SimpleNamespace(uuid="trip-1", start_time=TRIP_START))[0]


@pytest.mark.parametrize("status, stop_status, unworked", [
    ("skipped", "cancelled", True),     # removed from the trip
    ("cancelled", "cancelled", True),   # skip-and-finish
    ("cancelled", "in_progress", True), # a cancelled run
    ("completed", "skipped", False),    # visited, outcome skipped:*
    ("completed", "completed", False),
])
def test_a_stop_is_unworked_when_its_task_or_the_stop_itself_is_cancelled(status, stop_status, unworked):
    assert _loaded(status, stop_status).unworked is unworked


def test_a_removed_stop_has_no_location_check(monkeypatch):
    removed = stop(uuid="gone", status="skipped", unworked=True, completed_at=TRIP_START)
    kept = stop(uuid="kept", status="in_progress")
    monkeypatch.setattr(si, "_load_stops", lambda uow, trip: [removed, kept])
    monkeypatch.setattr(si, "_measure", lambda uow, trip, stops: {})
    out = si.location_checks(SimpleNamespace(), SimpleNamespace())
    assert [r["stop_uuid"] for r in out["stops"]] == ["kept"]
