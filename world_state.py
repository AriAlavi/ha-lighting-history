from dataclasses import dataclass
from datetime import datetime, timedelta
from math import cos, radians, sin
from zoneinfo import ZoneInfo

from astral import Observer
from astral.sun import azimuth, elevation

from cloud_coverage_gateway import CloudCoverageGateway
from terms import delta


_CHICAGO = Observer(latitude=41.8781, longitude=-87.6298)
_CHICAGO_TIMEZONE = ZoneInfo("America/Chicago")
_CLOUD_COVERAGE = CloudCoverageGateway(_CHICAGO.latitude, _CHICAGO.longitude)

_CLOUD_TERMS = ("cloud_coverage", "cloud_missing", "daylight*clear")


@dataclass(frozen=True)
class WorldDiff:
    """after - before for the world state; `elapsed` is the time between the captures."""

    elapsed: timedelta
    sun_elevation: float
    sun_azimuth: float  # shortest way round, (-180, 180]
    cloud_coverage: float | None  # None when either side is unknown
    terms: dict[str, float]


@dataclass(frozen=True)
class WorldSnapshot:
    local_datetime: datetime
    sun_elevation: float
    sun_azimuth: float
    cloud_coverage: float | None

    def terms(self) -> dict[str, float]:
        """Scaled model inputs for this state. The datetime is deliberately left out."""
        daylight = max(0.0, sin(radians(self.sun_elevation)))
        terms = {
            "sun_elevation": self.sun_elevation / 90,
            "sun_azimuth_sin": sin(radians(self.sun_azimuth)),
            "sun_azimuth_cos": cos(radians(self.sun_azimuth)),
            "daylight": daylight,
        }
        if self.cloud_coverage is None:
            terms["cloud_missing"] = 1.0
        else:
            terms["cloud_coverage"] = self.cloud_coverage / 100
            terms["daylight*clear"] = daylight * (1 - self.cloud_coverage / 100)
        return terms

    def diff(self, after: "WorldSnapshot") -> WorldDiff:
        """Describe the change from this state to `after`."""
        changes = delta(self.terms(), after.terms())
        cloud_change = None
        if self.cloud_coverage is None or after.cloud_coverage is None:
            # An unknown reading says nothing about how the clouds changed.
            changes = {name: change for name, change in changes.items() if name not in _CLOUD_TERMS}
        else:
            cloud_change = after.cloud_coverage - self.cloud_coverage
        return WorldDiff(
            elapsed=after.local_datetime - self.local_datetime,
            sun_elevation=after.sun_elevation - self.sun_elevation,
            sun_azimuth=180 - (180 - (after.sun_azimuth - self.sun_azimuth)) % 360,
            cloud_coverage=cloud_change,
            terms=changes,
        )


def BuildWorldSnapshot() -> WorldSnapshot:
    """Capture Chicago time, solar angles (azimuth clockwise from north), and cloud cover (%)."""
    now = datetime.now(_CHICAGO_TIMEZONE)
    return WorldSnapshot(
        local_datetime=now,
        sun_elevation=elevation(_CHICAGO, now),
        sun_azimuth=azimuth(_CHICAGO, now),
        cloud_coverage=_CLOUD_COVERAGE.get_cloud_coverage(),
    )
