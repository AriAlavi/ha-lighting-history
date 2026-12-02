from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from astral import Observer
from astral.sun import azimuth, elevation

from cloud_coverage_gateway import CloudCoverageGateway


_CHICAGO = Observer(latitude=41.8781, longitude=-87.6298)
_CHICAGO_TIMEZONE = ZoneInfo("America/Chicago")
_CLOUD_COVERAGE = CloudCoverageGateway(_CHICAGO.latitude, _CHICAGO.longitude)


@dataclass(frozen=True)
class WorldSnapshot:
    local_datetime: datetime
    sun_elevation: float
    sun_azimuth: float
    cloud_coverage: float | None


def BuildWorldSnapshot() -> WorldSnapshot:
    """Capture Chicago time, solar angles (azimuth clockwise from north), and cloud cover (%)."""
    now = datetime.now(_CHICAGO_TIMEZONE)
    return WorldSnapshot(
        local_datetime=now,
        sun_elevation=elevation(_CHICAGO, now),
        sun_azimuth=azimuth(_CHICAGO, now),
        cloud_coverage=_CLOUD_COVERAGE.get_cloud_coverage(),
    )
