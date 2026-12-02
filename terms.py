"""Helpers for the named, scaled numbers ("terms") that snapshots expose to the lux model."""


def curve(name: str, level: float) -> dict[str, float]:
    """Polynomial basis of a 0-1 level, so a linear model can learn a non-linear output curve."""
    return {name: level, f"{name}^2": level**2, f"{name}^3": level**3}


def delta(before: dict[str, float], after: dict[str, float]) -> dict[str, float]:
    """Return after - before for every term that changed; a term missing on one side is 0."""
    changes = {
        name: after.get(name, 0.0) - before.get(name, 0.0)
        for name in before.keys() | after.keys()
    }
    return {name: change for name, change in changes.items() if change}
