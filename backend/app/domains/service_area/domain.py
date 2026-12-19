from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.entrypoint.routes.common.errors import NotFoundError,BadRequestError
from models.common import ServiceArea as ServiceAreaModel
from app.dto.service_area import ServiceAreaRead, ServiceAreaCreate
from geoalchemy2 import WKTElement
from app.dto.service_area import ServiceAreaUpdate
from app.dto.service_area import (
    ClusterArea,
    ClusterPoint,
    OverlappingServiceArea,
    ServiceAreaBatchCreate,
    ServiceAreaBatchDelete,
    ServiceAreaClusterPreview,
    ServiceAreaClusterPreviewRequest,
)
from app.domains.service_area import clustering
from geoalchemy2.shape import to_shape
from shapely import wkt as shapely_wkt
from shapely.geometry import Point
from typing import List
import math

# an overlap thinner than this share of the boundary is a shared edge drawn by
# hand, not an area two service areas both claim
OVERLAP_MIN_SHARE = 1e-4


class ServiceAreaDomain:

    @staticmethod
    def create_service_area(uow: SqlAlchemyUnitOfWork, payload: ServiceAreaCreate) -> ServiceAreaRead:
        ServiceAreaDomain._ensure_names_free(uow, [payload.name])
        data = payload.model_dump(exclude={"geometry"})
        geometry = WKTElement(payload.geometry, srid=4326)
        service_area = ServiceAreaModel(**data)
        service_area.geometry = geometry
        uow.service_area_repository.save(model=service_area, commit=False)
        return ServiceAreaRead.from_orm(service_area)

    @staticmethod
    def update_service_area(uow: SqlAlchemyUnitOfWork, uuid: str, payload: ServiceAreaUpdate) -> ServiceAreaRead:
        service_area = uow.service_area_repository.find_one(uuid=uuid, is_deleted=False)
        if not service_area:
            raise NotFoundError('service_area not found')

        updates = payload.model_dump(exclude_unset=True)
        if 'name' in updates and updates['name'] != service_area.name:
            ServiceAreaDomain._ensure_names_free(uow, [updates['name']], exclude_uuid=uuid)
        for field, val in updates.items():
            if field == 'geometry':
                print(f"Updating geometry for service area {uuid} with value: {val}")
                setattr(service_area, field, WKTElement(val, srid=4326))
            else:
                setattr(service_area, field, val)
        uow.service_area_repository.save(model=service_area, commit=False)
        return ServiceAreaRead.from_orm(service_area)

    @staticmethod
    def delete_service_area(uow: SqlAlchemyUnitOfWork, uuid: str) -> ServiceAreaRead:
        service_area = uow.service_area_repository.find_one(uuid=uuid, is_deleted=False)
        if not service_area:
            raise NotFoundError('service_area not found')

        service_area.is_deleted = True
        uow.service_area_repository.save(model=service_area, commit=False)
        return ServiceAreaRead.from_orm(service_area)

    @staticmethod
    def cluster_preview(uow: SqlAlchemyUnitOfWork,
                        request: ServiceAreaClusterPreviewRequest) -> ServiceAreaClusterPreview:
        """Propose areas that tile the drawn boundary, one per customer cluster.

        Writes nothing. The customers are the query's matches (or everyone with
        a location) that fall inside the boundary; the shapes come back as WKT
        the batch create accepts unchanged.
        """
        from app.domains.customer.query import run_customer_query

        boundary = shapely_wkt.loads(request.boundary)
        if request.query is not None:
            # the clustering places pins, so only customers with a location
            pool = run_customer_query(
                uow, request.query.model_copy(update={"require_coordinates": True}))
        else:
            pool = uow.customer_repository.fetch_mappable_customers()

        inside, outside = [], 0
        for customer in pool:
            if customer.coordinates is None:
                continue
            pt = to_shape(customer.coordinates)
            if boundary.covers(Point(pt.x, pt.y)):
                inside.append((customer, (pt.x, pt.y)))
            else:
                outside += 1
        # stable input order, so the same seed gives the same areas
        inside.sort(key=lambda item: item[0].uuid)

        settings = clustering.ClusterSettings(
            k=request.k, min_size=request.min_size, max_size=request.max_size, seed=request.seed)
        k = clustering.resolve_k(len(inside), settings)
        tiled = clustering.partition(
            boundary, [ll for _, ll in inside], k,
            min_size=request.min_size, max_size=request.max_size, seed=request.seed)

        # numbered clockwise from north around the boundary's centre, so a
        # naming template's 1, 2, 3... reads in order around the map instead
        # of in whatever order k-means happened to number its clusters
        centre = boundary.centroid

        def clock_position(area):
            c = area.polygon.centroid
            return math.atan2(c.x - centre.x, c.y - centre.y) % (2 * math.pi)

        area_of_point = {}
        areas: List[ClusterArea] = []
        for index, area in enumerate(sorted(tiled.areas, key=clock_position)):
            for i in area.point_indexes:
                area_of_point[i] = index
            areas.append(ClusterArea(
                index=index,
                geometry=area.polygon.wkt,
                customer_count=len(area.point_indexes),
            ))
        points = [
            ClusterPoint(
                uuid=customer.uuid,
                name=customer.company_name or customer.full_name,
                lat=ll[1],
                lng=ll[0],
                area_index=area_of_point[i],
            )
            for i, (customer, ll) in enumerate(inside)
        ]

        # codes, translated by the client
        warnings = list(tiled.warnings)
        sizes = [a.customer_count for a in areas]
        if request.min_size is not None and any(s < request.min_size for s in sizes):
            warnings.append("below_min")
        if request.max_size is not None and any(s > request.max_size for s in sizes):
            warnings.append("above_max")

        return ServiceAreaClusterPreview(
            areas=areas,
            points=points,
            k=k,
            matched_outside_boundary=outside,
            overlapping_service_areas=ServiceAreaDomain._overlapping(uow, boundary),
            warnings=warnings,
        )

    @staticmethod
    def _overlapping(uow: SqlAlchemyUnitOfWork, boundary) -> List[OverlappingServiceArea]:
        """This tenant's live areas that genuinely overlap the boundary (allowed,
        but shown on review so nobody doubles up a district by accident)."""
        candidates = uow.service_area_repository._find_all_by_filters(filters=[
            ServiceAreaModel.is_deleted.is_(False),
            ServiceAreaModel.geometry.ST_Intersects(WKTElement(boundary.wkt, srid=4326)),
        ])
        out = []
        for area in candidates:
            shared = to_shape(area.geometry).intersection(boundary).area
            if shared > OVERLAP_MIN_SHARE * boundary.area:
                out.append(OverlappingServiceArea(uuid=area.uuid, name=area.name))
        return sorted(out, key=lambda a: a.name)

    @staticmethod
    def create_service_areas(uow: SqlAlchemyUnitOfWork, payload: ServiceAreaBatchCreate,
                             created_by_uuid: str) -> List[ServiceAreaRead]:
        """Create every reviewed area, or none. Names are checked up front, so
        a clash is reported by name instead of failing the commit halfway."""
        names = [a.name.strip() for a in payload.areas]
        if any(not n for n in names):
            raise BadRequestError("Every area needs a name")
        repeated = sorted({n for n in names if names.count(n) > 1})
        if repeated:
            raise BadRequestError(f"Names used more than once: {', '.join(repeated)}")
        ServiceAreaDomain._ensure_names_free(uow, names)

        created = []
        for area, name in zip(payload.areas, names):
            created.append(ServiceAreaDomain.create_service_area(
                uow, area.model_copy(update={"name": name, "created_by_uuid": created_by_uuid})))
        return created

    @staticmethod
    def delete_service_areas(uow: SqlAlchemyUnitOfWork,
                             payload: ServiceAreaBatchDelete) -> List[ServiceAreaRead]:
        """Soft-delete every selected area, or none.

        All or none because a partial delete is the worst outcome of a bulk
        action: the list refreshes, some rows are gone and some are not, and
        nobody can tell which. An area that is already deleted, or belongs to
        another company (the repository is tenant-scoped, so it simply is not
        found), refuses the whole batch.
        """
        uuids = list(dict.fromkeys(payload.uuids))
        areas = uow.service_area_repository._find_all_by_filters(filters=[
            ServiceAreaModel.uuid.in_(uuids),
            ServiceAreaModel.is_deleted.is_(False),
        ])
        missing = len(uuids) - len(areas)
        if missing:
            raise NotFoundError(
                f"{missing} of the {len(uuids)} selected service areas were not found; "
                "they may already be deleted. Nothing was deleted."
            )
        for area in areas:
            area.is_deleted = True
            uow.service_area_repository.save(model=area, commit=False)
        return [ServiceAreaRead.from_orm(a) for a in areas]

    @staticmethod
    def _ensure_names_free(uow: SqlAlchemyUnitOfWork, names: List[str], exclude_uuid: str = None):
        """Names are unique per company, deleted areas included (see the
        ServiceArea model). Checked here so a clash reads as which name is
        taken, not as the generic 409 the IntegrityError handler gives."""
        filters = [ServiceAreaModel.name.in_(names)]
        if exclude_uuid:
            filters.append(ServiceAreaModel.uuid != exclude_uuid)
        # the repository scopes this to the current company
        taken = uow.service_area_repository._find_all_by_filters(filters=filters)
        if not taken:
            return
        live = sorted(a.name for a in taken if not a.is_deleted)
        deleted = sorted(a.name for a in taken if a.is_deleted)
        parts = []
        if live:
            parts.append(f"A service area with this name already exists: {', '.join(live)}")
        if deleted:
            # a deleted area keeps its name: past trips still route by it
            parts.append(f"This name belongs to a deleted service area: {', '.join(deleted)}")
        raise BadRequestError(". ".join(parts))
