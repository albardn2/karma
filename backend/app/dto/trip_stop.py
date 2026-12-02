# app/dto/trip_stop.py

from enum import Enum
from typing import Optional, List
from app.dto.utc_datetime import CalendarDay, UtcDateTime
from app.dto.location import DeviceLocation

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from shapely import wkt as shapely_wkt
from shapely.geometry import Point
from geoalchemy2.elements import WKTElement, WKBElement
from app.entrypoint.routes.common.errors import BadRequestError
from pydantic import BaseModel, ConfigDict, field_validator
from shapely import wkb as shapely_wkb
from shapely import wkt as shapely_wkt
from shapely.geometry import Point
from geoalchemy2.elements import WKTElement, WKBElement
from app.utils.geom_utils import lat_lon_to_wkt
from app.utils.geom_utils import wkt_or_wkb_to_lat_lon


class TripStopStatus(str, Enum):
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class TripStopOrigin(str, Enum):
    ROUTE = "route"  # planned before the trip started
    MANUAL = "manual"  # added mid-trip by the driver, for a customer with a stored location
    # added mid-trip, and the customer's location was taken from the driver's
    # phone at that moment: the stop sits wherever the driver was, so its
    # distance to the driver proves nothing
    MANUAL_LOCATED_HERE = "manual_located_here"


MANUAL_ORIGINS = (TripStopOrigin.MANUAL.value, TripStopOrigin.MANUAL_LOCATED_HERE.value)


# A stop the operator is DONE with, whatever the verdict. Everything else —
# planned, in_progress, a status added later, a hand-written value — means the
# customer is still scheduled on a trip and must not be routed onto another
# one. Routing excludes by "not finished" rather than by listing the pending
# statuses, so a new status defaults to blocking (the safe direction) instead
# of silently double-booking customers.
FINISHED_TRIP_STOP_STATUSES = (
    TripStopStatus.COMPLETED.value,
    TripStopStatus.SKIPPED.value,
    TripStopStatus.CANCELLED.value,
)


class TripStopCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    created_by_uuid: Optional[str] = None
    trip_uuid: str
    coordinates: Optional[str] = None # lat,lon as input, transform to wkt upon load
    notes: Optional[str] = None
    status: TripStopStatus
    customer_uuid: Optional[str] = None
    index: Optional[int] = None
    outcome: Optional[str] = None
    sales: Optional[dict] = None

    # either pass coordinates or customer_uuid but not both

    @model_validator(mode="before")
    @classmethod
    def check_exclusive_fields(cls, values: dict) -> dict:
        coords = values.get("coordinates")
        customer_uuid = values.get("customer_uuid")
        if not coords and not customer_uuid:
            raise BadRequestError("Must set either `coordinates` or `customer_uuid`.")
        return values

    @field_validator("coordinates", mode="before")
    def parse_latlon_to_wkt(cls, v: str) -> str:
        """
        Expect `coordinates` as "lat,lon" (e.g. "29.7604,-95.3698").
        Convert to a WKT Point in the form "POINT(lon lat)".
        """
        if v is None:
            return v # optional
        return lat_lon_to_wkt(coords=v)  # This will raise BadRequestError if invalid


class ManualStopCreate(BaseModel):
    """Ad-hoc stop added by the driver mid-trip: either an existing customer
    or a brand-new one created on the spot."""
    model_config = ConfigDict(extra="forbid")

    customer_uuid: Optional[str] = None
    customer: Optional[dict] = None  # CustomerCreate fields for a new customer
    # "lat,lon" fallback used when the customer has no stored coordinates
    # (e.g. device geolocation at the shop)
    coordinates: Optional[str] = None
    # the phone's fix when the stop was added, kept on the stop as proof of
    # where the driver was; app versions that predate it send `coordinates` only
    device_location: Optional[DeviceLocation] = None

    @model_validator(mode="after")
    def check_exclusive(self):
        if bool(self.customer_uuid) == bool(self.customer):
            raise BadRequestError("Set exactly one of `customer_uuid` or `customer`.")
        return self


class TripStopUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    coordinates: Optional[str] = Field(
        None,
        description="WKT string representing a Point to update (e.g. 'POINT(-95.3698 29.7604)')",
    )
    notes: Optional[str] = None
    status: Optional[TripStopStatus] = None
    customer_uuid: Optional[str] = None

    @field_validator("coordinates", mode="before")
    def parse_latlon_to_wkt(cls, v: str) -> str:
        """
        Expect `coordinates` as "lat,lon" (e.g. "29.7604,-95.3698").
        Convert to a WKT Point in the form "POINT(lon lat)".
        """
        if v is None:
            return v # optional
        return lat_lon_to_wkt(coords=v)  # This will raise BadRequestError if invalid



class TripStopRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    uuid: str
    created_by_uuid: Optional[str] = None
    created_at: UtcDateTime
    trip_uuid: str
    coordinates: str
    notes: Optional[str] = None
    status: TripStopStatus
    customer_uuid: Optional[str] = None
    index: Optional[int] = None
    outcome: Optional[str] = None
    sales: Optional[dict] = None
    # resolved from the stop's trip -> workflow execution -> start_trip
    # operator; the driver assigned to the trip (enriched by the list route)
    assigned_username: Optional[str] = None
    # customer orders placed at this stop (enriched by the list route)
    order_uuids: List[str] = []


    @field_validator("coordinates", mode="before")
    def _wkb_or_wkt_to_latlon(cls, v):
        print(f"Validating coordinates: {v}")
        """
        Accept any of:
        - WKTElement → v.data is WKT
        - WKBElement → convert via to_shape
        - bytes/bytearray → shapely.wkb.loads
        - str (WKT) → shapely.wkt.loads
        Then extract lat,lon and return "lat,lon".
        """
        if v is None:
            return v
        return wkt_or_wkb_to_lat_lon(v)  # This will raise BadRequestError if invalid





class TripStopListParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trip_uuid: Optional[str] = None
    customer_uuid: Optional[str] = None
    status: Optional[TripStopStatus] = None
    intersects_area: Optional[str] = None

    page: int = Field(1, gt=0, description="Page number, starting at 1")
    per_page: int = Field(20, gt=0, le=100, description="Items per page, max 100")


class TripStopPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[TripStopRead]
    total_count: int
    page: int
    per_page: int
    pages: int


class TripStopHistoryParams(BaseModel):
    """A customer's past visit results, newest first (stop screen history table)."""
    model_config = ConfigDict(extra="forbid")

    customer_uuid: str
    # the stop being worked on right now — its own (possibly submitted) result
    # is already on screen above the table, so listing it again is noise
    exclude_uuid: Optional[str] = None

    # upper bound because (page-1)*per_page becomes a Postgres OFFSET bind:
    # an absurd page must 422 here, not overflow bigint into a 500
    page: int = Field(1, gt=0, le=1_000_000, description="Page number, starting at 1")
    per_page: int = Field(5, gt=0, le=100, description="Items per page, max 100")


class TripStopHistoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uuid: str
    # when the result was recorded (task-execution end time), falling back to
    # the stop's creation time for rows completed before end times were kept
    date: CalendarDay
    outcome: str
    notes: Optional[str] = None


class TripStopHistoryPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[TripStopHistoryItem]
    total_count: int
    page: int
    per_page: int
    pages: int
