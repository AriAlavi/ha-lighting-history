from dataclasses import dataclass
from enum import StrEnum

from Data.terms import curve, delta


class WLEDLightSource(StrEnum):
    OFFICE = "Office"
    SUS = "SUS"
    BAR = "Bar"
    COUCH = "Couch"
    UPPER_CABINET = "Upper Cabinet"
    LOWER_CABINET = "Lower Cabinet"


class WizLightSource(StrEnum):
    KITCHEN_1 = "Kitchen 1"
    KITCHEN_2 = "Kitchen 2"


# WiZ white temperatures are scaled to roughly 0-1 across this range.
_WARMEST_KELVIN = 2000
_KELVIN_SPAN = 4500


@dataclass(frozen=True)
class WLEDLightDiff:
    """after - before for one WLED light; `pattern` is (before, after)."""

    enabled: int  # (-1, 0, 1)
    brightness: int
    pattern: tuple[str, str]
    speed: int
    intensity: int
    r_color: int
    g_color: int
    b_color: int
    w_color: int
    terms: dict[str, float]


@dataclass(frozen=True)
class WIZLightDiff:
    """after - before for one WiZ light; `color_mode` and `effect` are (before, after)."""

    enabled: int  # (-1, 0, 1)
    brightness: int
    color_mode: tuple[str, str]
    r_color: int
    g_color: int
    b_color: int
    w_color: int
    color_temp_kelvin: int
    effect: tuple[str, str]
    terms: dict[str, float]


@dataclass(frozen=True)
class WLEDLight:
    enabled: bool
    brightness: int  # (0-255)
    pattern: str
    speed: int  # (0-100)
    intensity: int  # (0-100)
    r_color: int  # (0-255)
    g_color: int  # (0-255)
    b_color: int  # (0-255)
    w_color: int  # (0-255)

    def terms(self) -> dict[str, float]:
        """Scaled model inputs: raw fields, emitted light per channel, and a per-pattern group.

        Emitted light is brightness x channel, expanded with `curve` because LED output is
        not linear in the setting. The pattern group lets each pattern rescale that output.
        """
        brightness = self.brightness / 255
        emitted = {
            channel: brightness * getattr(self, f"{channel}_color") / 255 for channel in "rgbw"
        }
        terms = {
            "enabled": float(self.enabled),
            "brightness": brightness,
            "speed": self.speed / 100,
            "intensity": self.intensity / 100,
        }
        for channel, level in emitted.items():
            terms[f"{channel}_color"] = getattr(self, f"{channel}_color") / 255
            terms |= curve(f"out.{channel}", level)
        if self.pattern:
            group = f"pattern={self.pattern}"
            terms[group] = 1.0
            terms[f"{group}*brightness"] = brightness
            terms[f"{group}*brightness^2"] = brightness**2
            for channel, level in emitted.items():
                terms[f"{group}*out.{channel}"] = level
        return terms

    def diff(self, after: "WLEDLight") -> WLEDLightDiff:
        """Describe the change from this light state to `after`."""
        return WLEDLightDiff(
            enabled=after.enabled - self.enabled,
            brightness=after.brightness - self.brightness,
            pattern=(self.pattern, after.pattern),
            speed=after.speed - self.speed,
            intensity=after.intensity - self.intensity,
            r_color=after.r_color - self.r_color,
            g_color=after.g_color - self.g_color,
            b_color=after.b_color - self.b_color,
            w_color=after.w_color - self.w_color,
            terms=delta(self.terms(), after.terms()),
        )


@dataclass(frozen=True)
class WIZLight:
    enabled: bool
    brighttness: int  # (0-255)
    color_mode: str  # (rgbw, color_temp, brightness)
    r_color: int  # (0-255)
    g_color: int  # (0-255)
    b_color: int  # (0-255)
    w_color: int  # (0-255)
    color_temp_kelvin: int
    effect: str

    def terms(self) -> dict[str, float]:
        """Scaled model inputs: raw fields, emitted light per color mode, and string groups."""
        brightness = self.brighttness / 255
        lit = brightness > 0
        white = brightness if lit and self.color_mode == "color_temp" else 0.0
        warmth = (
            (self.color_temp_kelvin - _WARMEST_KELVIN) / _KELVIN_SPAN
            if self.color_temp_kelvin
            else 0.0
        )
        terms = {
            "enabled": float(self.enabled),
            "brightness": brightness,
            "color_temp": warmth,
            "out.white*color_temp": white * warmth,
        }
        # Brightness mode may be an effect with unknown colors, not white output.
        if self.color_mode == "brightness":
            terms |= curve("color_mode=brightness*brightness", brightness)
        terms |= curve("out.white", white)
        for channel in "rgbw":
            terms[f"{channel}_color"] = getattr(self, f"{channel}_color") / 255
            terms |= curve(f"out.{channel}", brightness * getattr(self, f"{channel}_color") / 255)
        if lit:
            terms[f"color_mode={self.color_mode}"] = 1.0
        if self.effect:
            group = f"effect={self.effect}"
            terms[group] = 1.0
            terms[f"{group}*brightness"] = brightness
            terms[f"{group}*brightness^2"] = brightness**2
        return terms

    def diff(self, after: "WIZLight") -> WIZLightDiff:
        """Describe the change from this light state to `after`."""
        return WIZLightDiff(
            enabled=after.enabled - self.enabled,
            brightness=after.brighttness - self.brighttness,
            color_mode=(self.color_mode, after.color_mode),
            r_color=after.r_color - self.r_color,
            g_color=after.g_color - self.g_color,
            b_color=after.b_color - self.b_color,
            w_color=after.w_color - self.w_color,
            color_temp_kelvin=after.color_temp_kelvin - self.color_temp_kelvin,
            effect=(self.effect, after.effect),
            terms=delta(self.terms(), after.terms()),
        )
