from dataclasses import dataclass


@dataclass(frozen=True)
class LocalSnapshot:
    apartment_sunlight: bool
    projector_on: bool
