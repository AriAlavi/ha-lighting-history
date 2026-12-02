from datetime import timedelta
from pathlib import Path

from Data.ha_snapshot import HomeAssistantSnapshot
from Model.features import encode
from Model.model import MODEL_PATH, RLSModel


# Snapshots further apart than this say too little about cause and effect to learn from.
MAX_GAP = timedelta(minutes=15)


def train_step(
    model: RLSModel, last_state: HomeAssistantSnapshot, current_state: HomeAssistantSnapshot
) -> bool:
    """Teach `model` the lux change from `last_state` to `current_state`.

    Returns False without training when the snapshots are out of order, more than
    MAX_GAP apart, or no newer than the last snapshot the model trained on.
    """
    diff = last_state.diff(current_state)
    if not timedelta(0) < diff.elapsed <= MAX_GAP:
        return False
    captured_at = current_state.world_snapshot.local_datetime
    if model.trained_through is not None and captured_at <= model.trained_through:
        return False
    model.update(encode(last_state, diff), diff.local_snapshot.living_room_lux)
    model.trained_through = captured_at
    return True


def TrainModel(
    last_state: HomeAssistantSnapshot,
    current_state: HomeAssistantSnapshot,
    model_path: Path = MODEL_PATH,
) -> bool:
    """Load the saved model, train it on one snapshot pair, and save it. See train_step."""
    model = RLSModel.load(model_path)
    trained = train_step(model, last_state, current_state)
    if trained:
        model.save(model_path)
    return trained
