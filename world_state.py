from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class WorldSnapshot:
    local_datetime: datetime
    sun_elevation: float
    sun_azimuth: float
