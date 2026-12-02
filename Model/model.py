"""Additive lux model trained one sample at a time with recursive least squares."""

import os
from datetime import datetime
from pathlib import Path

import numpy as np


MODEL_PATH = Path(__file__).resolve().parents[1] / "model_state.npz"

# Variance of the zero-mean prior on every weight (ridge strength = 1 / variance).
# Much weaker priors (100+) made predictions worse than "no change" until the samples
# clearly outnumbered the features.
PRIOR_VARIANCE = 1.0


class RLSModel:
    """Linear weights over named features; the feature list grows as new names are seen.

    There is no forgetting factor, so every sample counts equally and noise averages out.
    """

    def __init__(self):
        self.names: list[str] = []
        self._index: dict[str, int] = {}
        self.weights = np.zeros(0)
        self._covariance = np.zeros((0, 0))
        self.trained_through: datetime | None = None
        self.updates = 0

    def _grow(self, names: list[str]) -> None:
        if not names:
            return
        old = len(self.names)
        for name in names:
            self._index[name] = len(self.names)
            self.names.append(name)
        size = len(self.names)
        covariance = np.eye(size) * PRIOR_VARIANCE
        covariance[:old, :old] = self._covariance
        self._covariance = covariance
        self.weights = np.concatenate([self.weights, np.zeros(size - old)])

    def predict(self, features: dict[str, float]) -> float:
        """Sum the weighted features; names the model has never trained on contribute 0."""
        return float(
            sum(
                self.weights[self._index[name]] * value
                for name, value in features.items()
                if name in self._index
            )
        )

    def update(self, features: dict[str, float], target: float) -> None:
        """Fold one (features, target) sample into the weights."""
        self._grow([name for name in features if name not in self._index])
        columns = np.fromiter((self._index[name] for name in features), dtype=int)
        values = np.fromiter(features.values(), dtype=float)
        projected = self._covariance[:, columns] @ values
        scale = 1.0 + values @ projected[columns]
        error = target - self.weights[columns] @ values
        self.weights += projected * (error / scale)
        self._covariance -= np.outer(projected, projected) / scale
        self.updates += 1

    def save(self, path: Path = MODEL_PATH) -> None:
        """Write the model next to `path` and swap it in, so readers never see a partial file."""
        temporary = path.with_name(path.name + ".tmp")
        with open(temporary, "wb") as file:
            np.savez(
                file,
                names=np.array(self.names, dtype=str),
                weights=self.weights,
                covariance=self._covariance,
                trained_through=np.array(
                    self.trained_through.isoformat() if self.trained_through else ""
                ),
                updates=np.array(self.updates),
            )
        os.replace(temporary, path)

    @classmethod
    def load(cls, path: Path = MODEL_PATH) -> "RLSModel":
        """Read a saved model, or return an untrained one if none has been saved."""
        model = cls()
        if not path.exists():
            return model
        with np.load(path) as state:
            model.names = [str(name) for name in state["names"]]
            model._index = {name: column for column, name in enumerate(model.names)}
            model.weights = state["weights"]
            model._covariance = state["covariance"]
            trained_through = str(state["trained_through"])
            model.trained_through = (
                datetime.fromisoformat(trained_through) if trained_through else None
            )
            model.updates = int(state["updates"])
        return model
