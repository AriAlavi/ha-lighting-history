from dataclasses import dataclass


@dataclass(frozen=True)
class LocalSnapshot:
    apartment_sunlight: bool
    projector_on: bool
    office_lux: float
    living_room_lux: float
