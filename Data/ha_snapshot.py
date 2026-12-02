from dataclasses import dataclass
from datetime import datetime, timedelta

from Data.lights import (
    WizLightSource,
    WLEDLightSource,
    WLEDLight,
    WLEDLightDiff,
    WIZLight,
    WIZLightDiff,
)
from Data.local_state import LocalDiff, LocalSnapshot
from Data.world_state import WorldDiff, WorldSnapshot


@dataclass(frozen=True)
class SnapshotDiff:
    """The change between two snapshots, mirroring HomeAssistantSnapshot's layout."""

    world_snapshot: WorldDiff
    local_snapshot: LocalDiff
    wiz_lights: dict[WizLightSource, WIZLightDiff]
    wled_lights: dict[WLEDLightSource, WLEDLightDiff]

    @property
    def elapsed(self) -> timedelta:
        return self.world_snapshot.elapsed


@dataclass(frozen=True)
class HomeAssistantSnapshot:
    world_snapshot: WorldSnapshot
    local_snapshot: LocalSnapshot
    wiz_lights: dict[WizLightSource, WIZLight]
    wled_lights: dict[WLEDLightSource, WLEDLight]

    def diff(self, after: "HomeAssistantSnapshot") -> SnapshotDiff:
        """Describe the change from this snapshot to `after` (after - before)."""
        return SnapshotDiff(
            world_snapshot=self.world_snapshot.diff(after.world_snapshot),
            local_snapshot=self.local_snapshot.diff(after.local_snapshot),
            wiz_lights={
                source: light.diff(after.wiz_lights[source])
                for source, light in self.wiz_lights.items()
            },
            wled_lights={
                source: light.diff(after.wled_lights[source])
                for source, light in self.wled_lights.items()
            },
        )


@dataclass(frozen=True)
class HistoricalSnapshot:
    recorded_at: datetime
    data: HomeAssistantSnapshot
