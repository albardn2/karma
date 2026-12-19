"""Clustering customers into service areas that tile a drawn boundary.

The promises worth pinning: sizes respect min/max, the areas cover the
boundary with no gaps or overlaps, each customer lands in exactly one area,
every area is a single hole-free polygon, and the same seed gives the same
answer.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest
import shapely
from shapely import wkt as shapely_wkt
from shapely.geometry import Point, Polygon

from app.domains.service_area import clustering
from app.domains.service_area.clustering import ClusterSettings, balanced_kmeans, partition, resolve_k
from app.domains.service_area.domain import ServiceAreaDomain
from app.dto.service_area import ServiceAreaBatchCreate, ServiceAreaClusterPreviewRequest
from app.entrypoint.routes.common.errors import BadRequestError

# roughly 11 km x 11 km around Damascus
BOUNDARY = Polygon([(36.20, 33.45), (36.32, 33.45), (36.32, 33.55), (36.20, 33.55)])
SQUARE_WKT = "POLYGON((36.2 33.45, 36.32 33.45, 36.32 33.55, 36.2 33.55, 36.2 33.45))"


def _points(n, seed=1, boundary=BOUNDARY):
    rng = np.random.default_rng(seed)
    minx, miny, maxx, maxy = boundary.bounds
    out = []
    while len(out) < n:
        x, y = rng.uniform(minx, maxx), rng.uniform(miny, maxy)
        if boundary.contains(Point(x, y)):
            out.append((x, y))
    return out


def _cluster_and_tile(lonlat, k, lo=None, hi=None, seed=0, boundary=BOUNDARY):
    return partition(boundary, lonlat, k, lo, hi, seed=seed)


def _towns(n, seed, boundary=BOUNDARY, towns=6, spread=0.02):
    """Clumpy customers: a few towns, which is where naive clustering broke."""
    rng = np.random.default_rng(seed)
    minx, miny, maxx, maxy = boundary.bounds
    centres = rng.uniform([minx, miny], [maxx, maxy], (towns, 2))
    out = []
    while len(out) < n:
        x, y = centres[rng.integers(0, towns)] + rng.normal(0, spread, 2)
        if boundary.contains(Point(x, y)):
            out.append((x, y))
    return out


def _assert_tiles(boundary, result, n_points):
    polys = [a.polygon for a in result.areas]
    for p in polys:
        assert p.geom_type == "Polygon" and p.is_valid and not p.interiors
    union = shapely.union_all(polys)
    # no gaps: the union is the boundary (to float noise of the reprojection)
    assert union.symmetric_difference(boundary).area < boundary.area * 1e-9
    # no overlaps: the parts' areas add up to the whole
    assert abs(sum(p.area for p in polys) - boundary.area) < boundary.area * 1e-9
    # every customer is counted exactly once
    indexes = sorted(i for a in result.areas for i in a.point_indexes)
    assert indexes == list(range(n_points))


# --- resolve_k ------------------------------------------------------------

def test_k_from_max_is_the_fewest_areas_that_fit():
    assert resolve_k(100, ClusterSettings(k=None, min_size=None, max_size=30)) == 4


def test_k_or_max_is_required():
    with pytest.raises(BadRequestError):
        resolve_k(10, ClusterSettings(k=None, min_size=3, max_size=None))


@pytest.mark.parametrize("settings, n", [
    (ClusterSettings(k=5, min_size=10, max_size=None), 40),   # 5*10 > 40
    (ClusterSettings(k=3, min_size=None, max_size=10), 40),   # 3*10 < 40
    (ClusterSettings(k=12, min_size=None, max_size=None), 5), # more areas than customers
])
def test_impossible_limits_are_refused_with_a_reason(settings, n):
    with pytest.raises(BadRequestError):
        resolve_k(n, settings)


def test_no_customers_is_refused():
    with pytest.raises(BadRequestError):
        resolve_k(0, ClusterSettings(k=3, min_size=None, max_size=None))


# --- balanced_kmeans --------------------------------------------------------

def test_sizes_stay_within_min_and_max():
    lonlat = _points(120, seed=3)
    xy = clustering.project_points(BOUNDARY, lonlat)
    labels = balanced_kmeans(xy, 6, 15, 25, seed=0)
    sizes = np.bincount(labels, minlength=6)
    assert sizes.sum() == 120
    assert sizes.min() >= 15 and sizes.max() <= 25


def test_lopsided_customers_still_balance():
    # 90 customers bunched in one corner, 10 spread out: unconstrained k-means
    # would give the corner most of them
    corner = Polygon([(36.20, 33.45), (36.23, 33.45), (36.23, 33.48), (36.20, 33.48)])
    lonlat = _points(90, seed=4, boundary=corner) + _points(10, seed=5)
    xy = clustering.project_points(BOUNDARY, lonlat)
    labels = balanced_kmeans(xy, 4, 20, 30, seed=0)
    sizes = np.bincount(labels, minlength=4)
    assert sizes.min() >= 20 and sizes.max() <= 30


def test_same_seed_same_clusters_other_seed_may_differ():
    lonlat = _points(80, seed=6)
    xy = clustering.project_points(BOUNDARY, lonlat)
    a = balanced_kmeans(xy, 5, 10, 20, seed=7)
    b = balanced_kmeans(xy, 5, 10, 20, seed=7)
    assert np.array_equal(a, b)


# --- tile_boundary ------------------------------------------------------------

@pytest.mark.parametrize("n, k, lo, hi", [(60, 4, None, None), (150, 12, 8, 16), (40, 1, None, None)])
def test_areas_tile_the_boundary_exactly(n, k, lo, hi):
    lonlat = _points(n, seed=n)
    result = _cluster_and_tile(lonlat, k, lo, hi)
    _assert_tiles(BOUNDARY, result, n)


@pytest.mark.parametrize("seed", range(12))
def test_clumpy_customers_get_connected_areas_within_the_limits(seed):
    # the case that broke the first version: dissolving k-means clusters gave
    # areas in pieces, and rejoining the pieces broke the size limits
    rng = np.random.default_rng(100 + seed)
    n, k = int(rng.integers(150, 600)), int(rng.integers(4, 14))
    lo, hi = int(n / k * 0.8), int(n / k * 1.2)
    lonlat = _towns(n, seed=seed)
    result = _cluster_and_tile(lonlat, k, lo, hi, seed=seed)
    _assert_tiles(BOUNDARY, result, n)
    sizes = [len(a.point_indexes) for a in result.areas]
    assert len(sizes) == k
    assert min(sizes) >= lo and max(sizes) <= hi, sizes


def test_each_area_holds_exactly_the_customers_inside_it():
    lonlat = _towns(200, seed=8)
    result = _cluster_and_tile(lonlat, 6, 25, 45)
    for area in result.areas:
        for i in area.point_indexes:
            assert area.polygon.buffer(1e-9).covers(Point(lonlat[i]))


def test_concave_boundary_is_still_covered():
    # an L shape: clusters on the two arms can dissolve into pieces that the
    # repair has to rejoin
    l_shape = Polygon([(36.20, 33.45), (36.32, 33.45), (36.32, 33.47),
                       (36.22, 33.47), (36.22, 33.55), (36.20, 33.55)])
    lonlat = _points(80, seed=9, boundary=l_shape)
    result = _cluster_and_tile(lonlat, 6, 10, 16, boundary=l_shape)
    _assert_tiles(l_shape, result, 80)
    assert all(10 <= len(a.point_indexes) <= 16 for a in result.areas)


def test_customers_at_the_same_spot_share_one_area():
    spot = (36.25, 33.50)
    lonlat = _points(30, seed=10) + [spot] * 5
    result = _cluster_and_tile(lonlat, 3)
    _assert_tiles(BOUNDARY, result, 35)
    homes = {i for a in result.areas for i in a.point_indexes if i >= 30}
    owner = [a for a in result.areas if 30 in a.point_indexes][0]
    assert homes <= set(owner.point_indexes)


def test_a_ring_around_a_core_still_gives_hole_free_areas():
    # a ring of customers around a tight core: the core's area could end up
    # inside the ring's, a polygon with a hole, which cannot be stored
    centre = (36.26, 33.50)
    ring = [(centre[0] + 0.03 * np.cos(t), centre[1] + 0.03 * np.sin(t))
            for t in np.linspace(0, 2 * np.pi, 40, endpoint=False)]
    core = [(centre[0] + 0.001 * np.cos(t), centre[1] + 0.001 * np.sin(t))
            for t in np.linspace(0, 2 * np.pi, 8, endpoint=False)]
    lonlat = ring + core
    result = _cluster_and_tile(lonlat, 2)
    _assert_tiles(BOUNDARY, result, len(lonlat))


# --- DTOs -----------------------------------------------------------------

def test_preview_request_needs_k_or_max():
    with pytest.raises(ValueError):
        ServiceAreaClusterPreviewRequest(boundary=SQUARE_WKT)


def test_preview_request_refuses_min_above_max():
    with pytest.raises(ValueError):
        ServiceAreaClusterPreviewRequest(boundary=SQUARE_WKT, k=3, min_size=10, max_size=5)


def test_preview_request_refuses_a_non_polygon_boundary():
    with pytest.raises((ValueError, BadRequestError)):
        ServiceAreaClusterPreviewRequest(boundary="POINT(36 33)", k=3)


# --- domain: preview --------------------------------------------------------

def _customer(uuid, lng, lat):
    from geoalchemy2.shape import from_shape
    return SimpleNamespace(uuid=uuid, company_name=f"Shop {uuid}", full_name=None,
                           coordinates=from_shape(Point(lng, lat), srid=4326))


def test_preview_clusters_only_customers_inside_the_boundary():
    inside = [_customer(f"c{i}", x, y) for i, (x, y) in enumerate(_points(30, seed=11))]
    outside = [_customer("far", 37.0, 34.0)]
    uow = MagicMock()
    uow.customer_repository.fetch_mappable_customers.return_value = inside + outside
    uow.service_area_repository._find_all_by_filters.return_value = []

    preview = ServiceAreaDomain.cluster_preview(
        uow, ServiceAreaClusterPreviewRequest(boundary=SQUARE_WKT, k=3))

    assert preview.k == 3 and len(preview.areas) == 3
    assert preview.matched_outside_boundary == 1
    assert sum(a.customer_count for a in preview.areas) == 30
    assert {p.uuid for p in preview.points} == {c.uuid for c in inside}
    # the proposed shapes are what the create endpoint accepts
    for area in preview.areas:
        geom = shapely_wkt.loads(area.geometry)
        assert geom.geom_type == "Polygon" and geom.is_valid


def test_preview_lists_existing_areas_that_overlap_but_not_ones_that_only_touch():
    from geoalchemy2.shape import from_shape
    overlapping = SimpleNamespace(uuid="a1", name="Old north", geometry=from_shape(
        Polygon([(36.30, 33.53), (36.40, 33.53), (36.40, 33.60), (36.30, 33.60)]), srid=4326))
    touching = SimpleNamespace(uuid="a2", name="Next door", geometry=from_shape(
        Polygon([(36.32, 33.45), (36.40, 33.45), (36.40, 33.50), (36.32, 33.50)]), srid=4326))
    uow = MagicMock()
    uow.customer_repository.fetch_mappable_customers.return_value = [
        _customer(f"c{i}", x, y) for i, (x, y) in enumerate(_points(10, seed=12))]
    uow.service_area_repository._find_all_by_filters.return_value = [overlapping, touching]

    preview = ServiceAreaDomain.cluster_preview(
        uow, ServiceAreaClusterPreviewRequest(boundary=SQUARE_WKT, k=2))

    assert [a.name for a in preview.overlapping_service_areas] == ["Old north"]


# --- domain: batch create ---------------------------------------------------

def _batch(*names):
    return ServiceAreaBatchCreate(areas=[{"name": n, "geometry": SQUARE_WKT} for n in names])


def _batch_uow(taken=(), deleted=()):
    """The repository is tenant-scoped, so whatever it returns is THIS
    company's areas; another company's names never reach the check."""
    uow = MagicMock()
    uow.service_area_repository._find_all_by_filters.return_value = (
        [SimpleNamespace(name=n, is_deleted=False) for n in taken]
        + [SimpleNamespace(name=n, is_deleted=True) for n in deleted]
    )
    return uow


def test_batch_refuses_names_repeated_within_it():
    with pytest.raises(BadRequestError, match="more than once"):
        ServiceAreaDomain.create_service_areas(_batch_uow(), _batch("A-1", "A-1"), "u1")


def test_batch_refuses_taken_names_before_writing_anything():
    uow = _batch_uow(taken=["A-2"])
    with pytest.raises(BadRequestError, match="already exists: A-2"):
        ServiceAreaDomain.create_service_areas(uow, _batch("A-1", "A-2"), "u1")
    uow.service_area_repository.save.assert_not_called()


def test_batch_refuses_blank_names():
    with pytest.raises(BadRequestError, match="needs a name"):
        ServiceAreaDomain.create_service_areas(_batch_uow(), _batch("A-1", "  "), "u1")


def test_batch_says_when_a_name_belongs_to_a_deleted_area():
    with pytest.raises(BadRequestError, match="deleted service area: A-1"):
        ServiceAreaDomain.create_service_areas(_batch_uow(deleted=["A-1"]), _batch("A-1"), "u1")


def test_batch_name_check_goes_through_the_tenant_scoped_repository():
    uow = _batch_uow()
    _stub_flush(uow)
    ServiceAreaDomain.create_service_areas(uow, _batch("A-1"), "u1")
    uow.service_area_repository._find_all_by_filters.assert_called()
    uow.session.query.assert_not_called()  # an unscoped query would see other companies


def _stub_flush(uow):
    from datetime import datetime

    def flush(model, commit):  # what the real save's flush fills in
        model.uuid, model.created_at, model.is_deleted = f"id-{model.name}", datetime(2026, 1, 1), False
    uow.service_area_repository.save.side_effect = flush


def test_batch_creates_every_area_stamped_with_the_creator():
    uow = _batch_uow()
    _stub_flush(uow)
    created = ServiceAreaDomain.create_service_areas(uow, _batch(" A-1 ", "A-2"), "u1")
    saved = [call.kwargs["model"] for call in uow.service_area_repository.save.call_args_list]
    assert [m.name for m in saved] == ["A-1", "A-2"]
    assert all(m.created_by_uuid == "u1" for m in saved)
    assert len(created) == 2


# --- single create / rename ---------------------------------------------------

def test_single_create_names_the_clash_instead_of_a_generic_409():
    from app.dto.service_area import ServiceAreaCreate
    uow = _batch_uow(taken=["North"])
    with pytest.raises(BadRequestError, match="already exists: North"):
        ServiceAreaDomain.create_service_area(
            uow, ServiceAreaCreate(name="North", geometry=SQUARE_WKT))
    uow.service_area_repository.save.assert_not_called()


def _area(uuid="sa1", name="North"):
    return SimpleNamespace(uuid=uuid, name=name, description=None, geometry=SQUARE_WKT,
                           is_deleted=False, created_by_uuid=None,
                           created_at=__import__("datetime").datetime(2026, 1, 1))


def test_rename_to_a_taken_name_is_refused():
    from app.dto.service_area import ServiceAreaUpdate
    uow = _batch_uow(taken=["South"])
    uow.service_area_repository.find_one.return_value = _area()
    with pytest.raises(BadRequestError, match="already exists: South"):
        ServiceAreaDomain.update_service_area(uow, "sa1", ServiceAreaUpdate(name="South"))


def test_saving_an_area_under_its_own_name_is_not_a_clash():
    from app.dto.service_area import ServiceAreaUpdate
    uow = _batch_uow()
    uow.service_area_repository.find_one.return_value = _area()
    ServiceAreaDomain.update_service_area(
        uow, "sa1", ServiceAreaUpdate(name="North", description="edited"))
    uow.service_area_repository._find_all_by_filters.assert_not_called()
