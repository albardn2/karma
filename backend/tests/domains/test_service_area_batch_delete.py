"""Deleting several service areas at once from the list page: all or none."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.domains.service_area.domain import ServiceAreaDomain
from app.dto.service_area import ServiceAreaBatchDelete
from app.entrypoint.routes.common.errors import NotFoundError

WKT = "POLYGON((36.2 33.45,36.3 33.45,36.3 33.5,36.2 33.45))"


def _area(uuid):
    return SimpleNamespace(uuid=uuid, name=f"Area {uuid}", description=None, geometry=WKT,
                           is_deleted=False, created_by_uuid=None, created_at=datetime(2026, 1, 1))


def _uow(found):
    """`found` is what the tenant-scoped repository returns: this company's
    live areas among the requested uuids."""
    uow = MagicMock()
    uow.service_area_repository._find_all_by_filters.return_value = found
    return uow


def test_every_selected_area_is_soft_deleted():
    areas = [_area("a"), _area("b")]
    uow = _uow(areas)
    out = ServiceAreaDomain.delete_service_areas(uow, ServiceAreaBatchDelete(uuids=["a", "b"]))
    assert all(a.is_deleted for a in areas)
    assert [d.uuid for d in out] == ["a", "b"]
    assert uow.service_area_repository.save.call_count == 2


def test_one_missing_area_deletes_nothing():
    # "c" is already deleted, or another company's: the scoped lookup misses it
    areas = [_area("a"), _area("b")]
    uow = _uow(areas)
    with pytest.raises(NotFoundError, match="1 of the 3"):
        ServiceAreaDomain.delete_service_areas(uow, ServiceAreaBatchDelete(uuids=["a", "b", "c"]))
    assert not any(a.is_deleted for a in areas)
    uow.service_area_repository.save.assert_not_called()


def test_a_uuid_sent_twice_counts_once():
    uow = _uow([_area("a")])
    out = ServiceAreaDomain.delete_service_areas(uow, ServiceAreaBatchDelete(uuids=["a", "a"]))
    assert len(out) == 1


def test_lookup_is_tenant_scoped_and_skips_deleted_rows():
    uow = _uow([_area("a")])
    ServiceAreaDomain.delete_service_areas(uow, ServiceAreaBatchDelete(uuids=["a"]))
    uow.service_area_repository._find_all_by_filters.assert_called_once()
    uow.session.query.assert_not_called()  # an unscoped query would reach other companies
    filters = uow.service_area_repository._find_all_by_filters.call_args.kwargs["filters"]
    assert any("is_deleted" in str(f) for f in filters)


@pytest.mark.parametrize("uuids", [[], ["x"] * 501])
def test_empty_or_oversized_batches_are_refused(uuids):
    with pytest.raises(ValueError):
        ServiceAreaBatchDelete(uuids=uuids)
