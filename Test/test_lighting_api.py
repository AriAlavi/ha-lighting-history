import json
import os
import shutil
import sqlite3
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from API.contract import CONTRACT, validator_for


ROOT = Path(__file__).resolve().parents[1]
RESPONSE = validator_for("response")


class LightingScriptTest(unittest.TestCase):
    def setUp(self):
        # Run the real script with an isolated database and model, from a different cwd.
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.script = self.root / "lighting.py"
        shutil.copy(ROOT / "lighting.py", self.script)
        for package in ("API", "Data", "Technical", "Model"):
            shutil.copytree(ROOT / package, self.root / package, ignore=shutil.ignore_patterns("__pycache__"))
        self.state = deepcopy(CONTRACT["examples"][0]["state"])

    def invoke(self, payload, status=0):
        # Exercise the gateway's offline path without contacting the weather service.
        env = {**os.environ, "HTTPS_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}
        result = subprocess.run(
            [sys.executable, str(self.script)], input=payload, capture_output=True, encoding="utf-8",
            cwd=ROOT, env=env, timeout=30,
        )
        self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
        response = json.loads(result.stdout)
        RESPONSE.validate(response)
        return response

    def request(self, operation, status=0):
        return self.invoke(json.dumps({"operation": operation, "state": self.state}, ensure_ascii=False), status)

    def age_observations(self):
        with closing(sqlite3.connect(self.root / "db.sqlite3")) as db, db:
            db.execute("UPDATE snapshots SET local_datetime = '2020-01-01T00:00:00+00:00'")

    def test_train_then_evaluate_against_an_old_observation(self):
        self.assertEqual(self.request("evaluate", 1)["error"], "no_current_state")
        self.assertEqual(self.request("add_training_data"), {"trained": False})
        self.assertEqual(self.request("evaluate"), {"estimated_living_room_lux": 75.0})
        self.age_observations()
        self.assertEqual(self.request("add_training_data"), {"trained": False})
        self.state["local_snapshot"]["living_room_lux"] = 120
        self.state["wiz_lights"]["Kitchen 1"]["effect"] = "Lumière"
        self.state["wled_lights"]["Couch"]["brightness"] = 255
        self.assertEqual(self.request("add_training_data"), {"trained": True})
        self.age_observations()

        self.state["wled_lights"]["Couch"]["brightness"] = 64
        del self.state["local_snapshot"]["living_room_lux"]
        del self.state["local_snapshot"]["office_lux"]
        lux = self.request("evaluate")["estimated_living_room_lux"]
        self.assertLess(lux, 120)
        with closing(sqlite3.connect(self.root / "db.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM snapshots").fetchone(), (3,))
            self.assertEqual(db.execute("""
                SELECT effect FROM wiz_lights WHERE source = 'Kitchen 1'
                ORDER BY snapshot_id DESC LIMIT 1
            """).fetchone(), ("Lumière",))
            self.assertEqual(db.execute("""
                SELECT c.living_room_lux, d.living_room_lux, p.predicted_living_room_lux
                FROM predictions p
                JOIN prediction_snapshots c ON c.id = p.current_snapshot_id
                JOIN prediction_snapshots d ON d.id = p.desired_snapshot_id
                ORDER BY p.id
            """).fetchall(), [(75.0, 75.0, 75.0), (120.0, 120.0, lux)])

    def test_brightness_mode_trains_evaluates_and_records_predictions(self):
        light = self.state["wiz_lights"]["Kitchen 1"]
        light.update(color_mode="brightness", brightness=64, effect="Ocean")
        self.assertEqual(self.request("add_training_data"), {"trained": False})
        light["brightness"] = 255
        self.state["local_snapshot"]["living_room_lux"] = 120
        self.assertEqual(self.request("add_training_data"), {"trained": True})
        light["brightness"] = 64
        lux = self.request("evaluate")["estimated_living_room_lux"]
        self.assertLess(lux, 120)
        with closing(sqlite3.connect(self.root / "db.sqlite3")) as db:
            self.assertEqual(db.execute("""
                SELECT color_mode, brightness, r_color, g_color, b_color, w_color,
                       color_temp_kelvin, effect
                FROM prediction_wiz_lights WHERE source = 'Kitchen 1'
                ORDER BY snapshot_id
            """).fetchall(), [
                ("brightness", 255, 0, 0, 0, 0, 0, "Ocean"),
                ("brightness", 64, 0, 0, 0, 0, 0, "Ocean"),
            ])

    def test_invalid_requests_have_no_side_effects(self):
        del self.state["local_snapshot"]["office_lux"]
        for payload in (
            "", "null", "{} {}", '{"operation":"evaluate","state":NaN}',
            json.dumps({"operation": "unknown", "state": self.state}),
            json.dumps({"operation": "add_training_data", "state": self.state}),
            json.dumps({"operation": "evaluate", "state": self.state, "extra": 1}),
        ):
            with self.subTest(payload=payload):
                self.assertEqual(self.invoke(payload, 2)["error"], "invalid_request")
        self.assertFalse((self.root / "db.sqlite3").exists())

    def test_overlapping_adds_use_consecutive_observations(self):
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(self.request, ["add_training_data"] * 2))
        self.assertCountEqual(replies, [{"trained": False}, {"trained": True}])
        with closing(sqlite3.connect(self.root / "db.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM snapshots").fetchone(), (2,))

    def test_training_failure_preserves_the_observation(self):
        self.request("add_training_data")
        (self.root / "model_state.npz").write_bytes(b"invalid model")
        self.state["local_snapshot"]["living_room_lux"] = 90
        self.assertEqual(self.request("add_training_data", 1)["error"], "training_failed")
        with closing(sqlite3.connect(self.root / "db.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT living_room_lux FROM snapshots ORDER BY id").fetchall(),
                             [(75.0,), (90.0,)])
