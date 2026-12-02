from pathlib import Path

from features import DIFF, encode
from ha_snapshot import HomeAssistantSnapshot
from model import MODEL_PATH, RLSModel


def predict_lux(
    model: RLSModel, current_state: HomeAssistantSnapshot, desired_state: HomeAssistantSnapshot
) -> float:
    """Estimate living room lux after switching from `current_state` to `desired_state`.

    Only the change contributes: the starting-state weights describe drift between
    snapshots, not the switch, so an unchanged state predicts the current lux.
    The lux readings on `desired_state` are ignored.
    """
    features = encode(current_state, current_state.diff(desired_state))
    change = model.predict(
        {name: value for name, value in features.items() if name.startswith(DIFF)}
    )
    return max(0.0, current_state.local_snapshot.living_room_lux + change)


def Evaluate(
    current_state: HomeAssistantSnapshot,
    desired_state: HomeAssistantSnapshot,
    model_path: Path = MODEL_PATH,
) -> float:
    """Predict living room lux for `desired_state` using the saved model. See predict_lux."""
    return predict_lux(RLSModel.load(model_path), current_state, desired_state)
