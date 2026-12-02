from app.dto.utc_datetime import UtcDateTime
from typing import Optional, List

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.utils.geom_utils import wkt_or_wkb_to_lat_lon


class LocationTrackingConfigRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    # how often the app publishes a live position while tracking (global)
    live_ping_seconds: int
    trip_cadence_seconds: int
    history_cadence_seconds: int
    history_retention_days: int
    updated_at: Optional[UtcDateTime] = None


class LocationTrackingConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    live_ping_seconds: Optional[int] = Field(None, gt=0, le=3600)
    trip_cadence_seconds: Optional[int] = Field(None, gt=0, le=3600)
    history_cadence_seconds: Optional[int] = Field(None, gt=0, le=86400)
    history_retention_days: Optional[int] = Field(None, gt=0, le=365)


class LiveWindowSetting(BaseModel):
    """How recent a driver's last fix must be for the live maps to show it as
    live (green) rather than stale (gray). One value for the whole platform."""
    model_config = ConfigDict(extra="forbid")

    minutes: int = Field(gt=0, le=1440)


class LocationPingRead(BaseModel):
    """A stored sample, serialized for playback."""
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    coordinates: str  # "lat,lon"
    recorded_at: UtcDateTime
    speed: Optional[float] = None
    heading: Optional[float] = None
    accuracy: Optional[float] = None
    trip_uuid: Optional[str] = None

    @field_validator("coordinates", mode="before")
    def _to_lat_lon(cls, v):
        return wkt_or_wkb_to_lat_lon(v)


class LocationSeriesRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: List[LocationPingRead]
    total_count: int


class LocationHistoryParams(BaseModel):
    """Query window for a user's stored history."""
    model_config = ConfigDict(extra="forbid")

    from_time: Optional[UtcDateTime] = None
    to_time: Optional[UtcDateTime] = None
    # cap a single response; playback UIs can page or widen cadence instead
    limit: int = Field(5000, gt=0, le=20000)


class DeviceLocation(BaseModel):
    """One GPS fix from the driver's phone, sent with the action it vouches for."""
    model_config = ConfigDict(extra="forbid")

    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    accuracy_m: Optional[float] = Field(None, ge=0)
    # when the phone took the fix, which can be well before the request (a
    # last-known position); the server's clock is used when absent
    recorded_at: Optional[UtcDateTime] = None
