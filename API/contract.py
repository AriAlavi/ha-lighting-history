import json
from pathlib import Path

from jsonschema import Draft202012Validator


CONTRACT = json.loads(Path(__file__).with_suffix(".schema.json").read_text(encoding="utf-8"))


def validator_for(definition: str) -> Draft202012Validator:
    """Select a message or state definition and retain its local references."""
    return Draft202012Validator({"$defs": CONTRACT["$defs"], "$ref": f"#/$defs/{definition}"})
