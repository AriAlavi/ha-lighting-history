from dataclasses import dataclass
from enum import StrEnum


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


@dataclass(frozen=True)
class WIZLight:
    enabled: bool
    brighttness: int  # (0-255)
    color_mode: str  # (rgbw, color_temp)
    r_color: int  # (0-255)
    g_color: int  # (0-255)
    b_color: int  # (0-255)
    w_color: int  # (0-255)
    color_temp_kelvin: int
    effect: str
