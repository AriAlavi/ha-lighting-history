"""Turn a starting snapshot and a diff into the named inputs of the lux model."""

from Data.ha_snapshot import HomeAssistantSnapshot, SnapshotDiff


BASE = "base:"
DIFF = "diff:"


def _flatten(prefix: str, world: dict, local: dict, wiz: dict, wled: dict) -> dict[str, float]:
    features = {f"{prefix}world:{name}": value for name, value in world.items()}
    features |= {f"{prefix}local:{name}": value for name, value in local.items()}
    for kind, lights in (("wiz", wiz), ("wled", wled)):
        for source, terms in lights.items():
            features |= {
                f"{prefix}{kind}:{source.value}:{name}": value for name, value in terms.items()
            }
    return {name: value for name, value in features.items() if value}


def encode(base: HomeAssistantSnapshot, diff: SnapshotDiff) -> dict[str, float]:
    """Return the non-zero model inputs: the starting state under `base:`, the change under `diff:`."""
    features = {f"{BASE}bias": 1.0}
    features |= _flatten(
        BASE,
        base.world_snapshot.terms(),
        base.local_snapshot.terms(),
        {source: light.terms() for source, light in base.wiz_lights.items()},
        {source: light.terms() for source, light in base.wled_lights.items()},
    )
    features |= _flatten(
        DIFF,
        diff.world_snapshot.terms,
        diff.local_snapshot.terms,
        {source: light.terms for source, light in diff.wiz_lights.items()},
        {source: light.terms for source, light in diff.wled_lights.items()},
    )
    return features
