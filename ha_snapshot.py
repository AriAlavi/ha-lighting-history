import json
from dataclasses import dataclass
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

from datetime import datetime, timedelta
from local_state import LocalDiff, LocalSnapshot
from lights import (
    WizLightSource,
    WLEDLightSource,
    WLEDLight,
    WLEDLightDiff,
    WIZLight,
    WIZLightDiff,
)
from world_state import BuildWorldSnapshot, WorldDiff, WorldSnapshot


_CONTRACT = Draft202012Validator(
    json.loads(Path(__file__).with_suffix(".schema.json").read_text(encoding="utf-8"))
)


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


# WLED's static pattern ignores the speed and intensity sliders.
_STATIC_WLED_PATTERN = "Solid"


def _wiz_light(light: dict) -> WIZLight:
    """Build a WiZ light, zeroing fields that do not describe what it is emitting."""
    brightness = int(light["brightness"]) if light["enabled"] else 0
    # Only the active color mode's fields are current, and a dark light has none.
    mode = light["color_mode"] if brightness else None
    rgbw = mode == "rgbw"
    return WIZLight(
        enabled=light["enabled"],
        brighttness=brightness,
        color_mode=light["color_mode"],
        r_color=int(light["r_color"]) if rgbw else 0,
        g_color=int(light["g_color"]) if rgbw else 0,
        b_color=int(light["b_color"]) if rgbw else 0,
        w_color=int(light["w_color"]) if rgbw else 0,
        color_temp_kelvin=int(light["color_temp_kelvin"])
        if mode == "color_temp"
        else 0,
        effect=light["effect"] if brightness else "",
    )


def _wled_light(light: dict) -> WLEDLight:
    """Build a WLED light, zeroing fields that do not describe what it is emitting."""
    brightness = int(light["brightness"]) if light["enabled"] else 0
    lit = brightness > 0
    pattern = light["pattern"] if lit else ""
    animated = lit and pattern != _STATIC_WLED_PATTERN
    return WLEDLight(
        enabled=light["enabled"],
        brightness=brightness,
        pattern=pattern,
        speed=int(light["speed"]) if animated else 0,
        intensity=int(light["intensity"]) if animated else 0,
        r_color=int(light["r_color"]) if lit else 0,
        g_color=int(light["g_color"]) if lit else 0,
        b_color=int(light["b_color"]) if lit else 0,
        w_color=int(light["w_color"]) if lit else 0,
    )


def HomeAssistantSnapshotFromJSON(json_data: str) -> HomeAssistantSnapshot:
    """Parse ha_snapshot.schema.json input and capture the world state locally.

    Light fields left over from an earlier state are zeroed so that equal light
    output always parses to equal values: everything except `enabled` and the WiZ
    `color_mode` on a light that is off or at brightness 0, the fields of the WiZ
    color mode that is not active, and speed and intensity under WLED's static
    "Solid" pattern.

    Raises ValueError for malformed JSON or a payload that violates the contract.
    """
    data = json.loads(json_data)
    try:
        _CONTRACT.validate(data)
    except ValidationError as error:
        raise ValueError(f"{error.json_path}: {error.message}") from error

    wiz_lights = {
        WizLightSource(name): _wiz_light(light)
        for name, light in data["wiz_lights"].items()
    }
    wled_lights = {
        WLEDLightSource(name): _wled_light(light)
        for name, light in data["wled_lights"].items()
    }
    local = data["local_snapshot"]
    return HomeAssistantSnapshot(
        world_snapshot=BuildWorldSnapshot(),
        local_snapshot=LocalSnapshot(
            apartment_sunlight=local["apartment_sunlight"],
            projector_on=local["projector_on"],
            office_lux=float(local["office_lux"]),
            living_room_lux=float(local["living_room_lux"]),
        ),
        wiz_lights=wiz_lights,
        wled_lights=wled_lights,
    )
