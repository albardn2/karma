# app/dto/service_area.py
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Optional, List
from app.dto.utc_datetime import UtcDateTime
from shapely import wkb
from shapely import wkt as shapely_wkt
from geoalchemy2.elements import WKBElement, WKTElement
from app.entrypoint.routes.common.errors import BadRequestError
from shapely.geometry import shape
from geoalchemy2.shape import to_shape
from app.dto.customer_query import CustomerQuery

# the most areas one clustering run may propose, and one batch may create
MAX_CLUSTER_AREAS = 100


class ServiceAreaCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    created_by_uuid: Optional[str] = None
    name: str
    description: Optional[str] = None
    geometry: str

    @field_validator("geometry", mode="before")
    def validate_geometry(cls, v):
        """
        Ensure that `v` is a valid Polygon in WKT form.
        Raises ValueError if:
         - v is not a string
         - v cannot be parsed as WKT
         - parsed geometry is not a Polygon or is invalid
        """
        if not isinstance(v, str):
            raise BadRequestError("`geometry` must be a WKT string representing a Polygon")

        try:
            geom = shapely_wkt.loads(v)
        except Exception as e:
            raise BadRequestError(f"Invalid WKT format: {e}")

        if geom.geom_type != "Polygon":
            raise BadRequestError(f"Geometry must be a Polygon, got {geom.geom_type}")

        if not geom.is_valid:
            raise BadRequestError("Geometry must be a valid (non‐self‐intersecting) Polygon")

        return v


class ServiceAreaUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    created_by_uuid: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    geometry: Optional[str] = None

    @field_validator("geometry", mode="before")
    def validate_geometry(cls, v):
        """
        Ensure that `v` is a valid Polygon in WKT form.
        Raises ValueError if:
         - v is not a string
         - v cannot be parsed as WKT
         - parsed geometry is not a Polygon or is invalid
        """
        if not isinstance(v, str):
            raise BadRequestError("`geometry` must be a WKT string representing a Polygon")

        try:
            geom = shapely_wkt.loads(v)
        except Exception as e:
            raise BadRequestError(f"Invalid WKT format: {e}")

        if geom.geom_type != "Polygon":
            raise BadRequestError(f"Geometry must be a Polygon, got {geom.geom_type}")

        if not geom.is_valid:
            raise BadRequestError("Geometry must be a valid (non‐self‐intersecting) Polygon")

        return v


class ServiceAreaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    uuid: str
    created_by_uuid: Optional[str] = None
    created_at: UtcDateTime
    name: str
    description: Optional[str] = None
    geometry: str
    is_deleted: bool
    @field_validator("geometry", mode="before")
    def _ensure_wkt(cls, v):
        """
        Convert any GeoAlchemy2 geometry element (WKBElement or WKTElement)
        into a plain WKT string before Pydantic serializes it.
        """
        if v is None:
            return v

        # 1) If it’s already a Python string (assume valid WKT), return unchanged
        if isinstance(v, str):
            return v

        # 2) If it’s a WKTElement, v.data holds the WKT text
        if isinstance(v, WKTElement):
            return v.data

        # 3) If it’s a WKBElement, use geoalchemy2.shape.to_shape(...) to get a Shapely geometry, then .wkt
        if isinstance(v, WKBElement):
            shapely_geom = to_shape(v)
            return shapely_geom.wkt

        # 4) If it’s raw bytes, attempt Shapely WKB load
        if isinstance(v, (bytes, bytearray)):
            try:
                from shapely import wkb
                geom = wkb.loads(bytes(v))
                return geom.wkt
            except Exception:
                pass

        # Otherwise, return as‐is (Pydantic will error if it’s not a string)
        return v


class ServiceAreaListParams(BaseModel):
    """Pagination and filter parameters for listing service areas."""
    model_config = ConfigDict(extra="forbid")

    uuid: Optional[str] = None
    created_by_uuid: Optional[str] = None
    name: Optional[str] = None
    intersects_polygon: Optional[str] = None  # WKT format for polygon geometry

    page: int = Field(1, gt=0, description="Page number, starting at 1")
    per_page: int = Field(20, gt=0, le=100, description="Items per page, max 100")


class ServiceAreaPage(BaseModel):
    """Paginated service area list response."""
    model_config = ConfigDict(extra="forbid")

    items: List[ServiceAreaRead] = Field(..., description="List of service areas on this page")
    total_count: int = Field(..., description="Total number of service areas matching filters")
    page: int = Field(..., description="Current page number")
    per_page: int = Field(..., description="Number of items per page")
    pages: int = Field(..., description="Total number of pages")


class ServiceAreaClusterPreviewRequest(BaseModel):
    """Split a drawn boundary into areas by clustering the customers inside it.

    `query` narrows WHICH customers are clustered (the same toolbar as the
    maps); without it every customer with a location inside the boundary
    counts. Either `k` or `max_size` must be set: with k blank, the fewest
    areas that keep each one at or under max_size.
    """
    model_config = ConfigDict(extra="forbid")

    boundary: str
    query: Optional[CustomerQuery] = None
    k: Optional[int] = Field(None, ge=1, le=MAX_CLUSTER_AREAS)
    min_size: Optional[int] = Field(None, ge=1)
    max_size: Optional[int] = Field(None, ge=1)
    # a different seed starts k-means from a different layout ("shuffle")
    seed: int = Field(0, ge=0, le=2**31 - 1)

    @field_validator("boundary", mode="before")
    def validate_boundary(cls, v):
        return ServiceAreaCreate.validate_geometry(v)

    @model_validator(mode="after")
    def sizes_make_sense(self):
        if self.k is None and self.max_size is None:
            raise ValueError("set the number of areas (k), or a maximum per area")
        if self.min_size is not None and self.max_size is not None and self.min_size > self.max_size:
            raise ValueError("the minimum per area is larger than the maximum")
        return self


class ClusterPoint(BaseModel):
    uuid: str
    name: Optional[str] = None
    lat: float
    lng: float
    area_index: int


class ClusterArea(BaseModel):
    index: int
    geometry: str  # WKT POLYGON, ready for ServiceAreaCreate
    customer_count: int


class OverlappingServiceArea(BaseModel):
    uuid: str
    name: str


class ServiceAreaClusterPreview(BaseModel):
    areas: List[ClusterArea]
    points: List[ClusterPoint]
    k: int
    # customers the query matched that lie outside the boundary, so not clustered
    matched_outside_boundary: int
    overlapping_service_areas: List[OverlappingServiceArea]
    # codes: merged_enclosed, location_over_max, below_min, above_max
    warnings: List[str]


class ServiceAreaBatchCreate(BaseModel):
    """The reviewed clusters, created together: all of them or none."""
    model_config = ConfigDict(extra="forbid")

    areas: List[ServiceAreaCreate] = Field(..., min_length=1, max_length=MAX_CLUSTER_AREAS)


class ServiceAreaBatchDelete(BaseModel):
    """Soft-delete the selected areas together: all of them or none."""
    model_config = ConfigDict(extra="forbid")

    uuids: List[str] = Field(..., min_length=1, max_length=500)
