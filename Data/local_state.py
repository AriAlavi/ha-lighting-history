from dataclasses import dataclass

from Data.terms import delta


# Sensor readings are consequences of a state change, so they are never diffed as inputs.
_SENSOR_TERMS = ("office_lux", "living_room_lux")


@dataclass(frozen=True)
class LocalDiff:
    """after - before for the local state; `terms` leaves out the lux sensors."""

    apartment_sunlight: int  # (-1, 0, 1)
    projector_on: int  # (-1, 0, 1)
    office_lux: float
    living_room_lux: float
    terms: dict[str, float]


@dataclass(frozen=True)
class LocalSnapshot:
    apartment_sunlight: bool
    projector_on: bool
    office_lux: float
    living_room_lux: float

    def terms(self) -> dict[str, float]:
        """Scaled model inputs for this state."""
        return {
            "apartment_sunlight": float(self.apartment_sunlight),
            "projector_on": float(self.projector_on),
            "office_lux": self.office_lux / 1000,
            "living_room_lux": self.living_room_lux / 1000,
        }

    def diff(self, after: "LocalSnapshot") -> LocalDiff:
        """Describe the change from this state to `after`."""
        changes = delta(self.terms(), after.terms())
        return LocalDiff(
            apartment_sunlight=after.apartment_sunlight - self.apartment_sunlight,
            projector_on=after.projector_on - self.projector_on,
            office_lux=after.office_lux - self.office_lux,
            living_room_lux=after.living_room_lux - self.living_room_lux,
            terms={name: change for name, change in changes.items() if name not in _SENSOR_TERMS},
        )
