"""The driving view's road leg: right stop, right way round, honest when the
router is down."""
import inspect
from types import SimpleNamespace

import pytest
import requests
from geoalchemy2 import WKTElement

from app.domains.trip import navigation
from app.domains.trip.navigation import road_leg, stop_lonlat
from app.entrypoint.routes.common.errors import BadRequestError, NotFoundError


def run(*stops):
    return SimpleNamespace(trips=[SimpleNamespace(stops=[
        SimpleNamespace(task_execution_uuid=te, coordinates=c) for te, c in stops])])


def point(lon, lat):
    return WKTElement(f"POINT({lon} {lat})", srid=4326)


def test_the_stop_is_found_by_its_task_execution():
    wfe = run(("te-a", point(36.1, 33.1)), ("te-b", point(36.2, 33.2)))
    assert stop_lonlat(wfe, "te-b") == (36.2, 33.2)


def test_a_stop_of_another_trip_is_refused():
    with pytest.raises(NotFoundError):
        stop_lonlat(run(("te-a", point(36.1, 33.1))), "te-z")
    with pytest.raises(NotFoundError):
        stop_lonlat(SimpleNamespace(trips=[]), "te-a")


def test_a_stop_without_a_location_is_refused():
    with pytest.raises(BadRequestError):
        stop_lonlat(run(("te-a", None)), "te-a")


class Answer:
    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status

    def raise_for_status(self):
        if self.status != 200:
            raise requests.HTTPError(self.status)

    def json(self):
        return self.payload


def test_the_leg_comes_back_lat_lon_with_its_length_and_time(monkeypatch):
    asked = []
    monkeypatch.setattr(navigation.requests, "get", lambda url, **kw: asked.append((url, kw)) or Answer({
        "routes": [{"geometry": {"coordinates": [[36.1, 33.1], [36.2, 33.2]]}, "distance": 900.5, "duration": 80}]}))
    assert road_leg((36.1, 33.1), (36.2, 33.2)) == {
        "path": [[33.1, 36.1], [33.2, 36.2]], "distance_m": 900.5, "duration_s": 80}
    url, kwargs = asked[0]
    assert url.endswith("/36.100000,33.100000;36.200000,33.200000")
    assert kwargs["timeout"] <= 6


@pytest.mark.parametrize("answer", [
    Answer({}, status=429), Answer({"code": "NoRoute"}), Answer({"routes": []}), requests.Timeout()])
def test_a_router_failure_gives_no_path_not_a_straight_line(monkeypatch, answer):
    def get(url, **kw):
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(navigation.requests, "get", get)
    assert road_leg((36.1, 33.1), (36.2, 33.2)) == {"path": [], "distance_m": None, "duration_s": None}


def test_the_route_checks_access_and_reads_only():
    from app.entrypoint.routes.common.permissions import READ_SHAPED_POST_ENDPOINTS
    from app.entrypoint.routes.workflow_execution import routes

    src = inspect.getsource(routes.navigation_leg)
    assert "_assert_execution_access(uow, workflow_exe)" in src
    assert "commit" not in src
    assert "workflow_execution.navigation_leg" in READ_SHAPED_POST_ENDPOINTS
