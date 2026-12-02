"""One lighting history request on stdin, one JSON response on stdout."""

import json
import logging
import sys

from filelock import FileLock
from jsonschema import ValidationError

from API.contract import validator_for
from API.ha_snapshot import build_snapshot
from Model.evaluate import Evaluate
from Model.model import MODEL_PATH
from Model.train import TrainModel
from Technical.data_repository import repository


_REQUEST = validator_for("request")


def _invalid_constant(value: str):
    raise ValueError(f"{value} is not a JSON number")


def handle_request(request: dict) -> tuple[dict, int]:
    """Process a validated request while keeping the history and model in sync across calls."""
    state = request["state"]
    with FileLock(str(MODEL_PATH) + ".lock"):
        if request["operation"] == "add_training_data":
            current = build_snapshot(state)
            previous = repository.get_last_snapshot()
            repository.save_snapshot(current)
            try:
                trained = previous is not None and TrainModel(previous.data, current, MODEL_PATH)
            except Exception:
                logging.exception("Training failed after saving the observation")
                return {"error": "training_failed", "message": "Observation saved, but training failed."}, 1
            return {"trained": trained}, 0

        previous = repository.get_last_snapshot()
        if previous is None:
            return {"error": "no_current_state", "message": "Add an observation before evaluating."}, 1
        current = previous.data
        desired_local = {
            "office_lux": current.local_snapshot.office_lux,
            "living_room_lux": current.local_snapshot.living_room_lux,
            **state["local_snapshot"],
        }
        desired = build_snapshot({**state, "local_snapshot": desired_local})
        lux = Evaluate(current, desired, MODEL_PATH)
        return {"estimated_living_room_lux": lux}, 0


def main() -> int:
    try:
        request = json.load(sys.stdin.buffer, parse_constant=_invalid_constant)
        _REQUEST.validate(request)
    except (ValueError, ValidationError, RecursionError) as error:
        message = f"{error.json_path}: {error.message}" if isinstance(error, ValidationError) else str(error)
        print(json.dumps({"error": "invalid_request", "message": message}))
        return 2

    try:
        response, status = handle_request(request)
        output = json.dumps(response, allow_nan=False)
    except Exception:
        logging.exception("Lighting request failed")
        output = json.dumps({"error": "internal_error", "message": "Could not complete the lighting request."})
        status = 1
    print(output)
    return status


if __name__ == "__main__":
    sys.exit(main())
