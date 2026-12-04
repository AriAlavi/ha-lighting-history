import json
import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from API.contract import CONTRACT
from API.ha_snapshot import HomeAssistantSnapshotFromJSON
from Data.ha_snapshot import HomeAssistantSnapshot
from Data.lights import WIZLight, WLEDLightSource
from Model.evaluate import Evaluate, predict_lux
from Model.model import PRIOR_VARIANCE, RLSModel
from Model.train import TrainModel


EXAMPLE = json.dumps(CONTRACT["examples"][0]["state"])
COUCH = WLEDLightSource.COUCH


def example_snapshot() -> HomeAssistantSnapshot:
    with patch("Technical.cloud_coverage_gateway.CloudCoverageGateway.get_cloud_coverage", return_value=62.0):
        return HomeAssistantSnapshotFromJSON(EXAMPLE)


def later(snapshot: HomeAssistantSnapshot, minutes: float, **local) -> HomeAssistantSnapshot:
    world = snapshot.world_snapshot
    return replace(
        snapshot,
        world_snapshot=replace(
            world, local_datetime=world.local_datetime + timedelta(minutes=minutes)
        ),
        local_snapshot=replace(snapshot.local_snapshot, **local),
    )


def with_couch(snapshot: HomeAssistantSnapshot, **changes) -> HomeAssistantSnapshot:
    lights = dict(snapshot.wled_lights)
    lights[COUCH] = replace(lights[COUCH], **changes)
    return replace(snapshot, wled_lights=lights)


class SnapshotDiffTest(unittest.TestCase):
    def test_unchanged_snapshot_has_no_changes(self):
        snapshot = example_snapshot()
        diff = snapshot.diff(snapshot)
        self.assertEqual(diff.elapsed, timedelta(0))
        self.assertEqual(diff.world_snapshot.terms, {})
        self.assertEqual(diff.local_snapshot.terms, {})
        self.assertTrue(all(not light.terms for light in diff.wled_lights.values()))
        self.assertTrue(all(not light.terms for light in diff.wiz_lights.values()))

    def test_light_change_is_after_minus_before(self):
        before = example_snapshot()
        after = with_couch(before, brightness=164, pattern="Rainbow")
        couch = before.diff(after).wled_lights[COUCH]
        self.assertEqual(couch.brightness, 100)
        self.assertEqual(couch.pattern, ("Solid", "Rainbow"))
        self.assertEqual(couch.terms["pattern=Rainbow"], 1.0)
        self.assertEqual(couch.terms["pattern=Solid"], -1.0)
        self.assertAlmostEqual(couch.terms["brightness"], 100 / 255)
        self.assertEqual(after.diff(before).wled_lights[COUCH].brightness, -100)

    def test_brightness_mode_curve_and_transitions(self):
        brightness = WIZLight(True, 128, "brightness", 0, 0, 0, 0, 0, "Ocean")
        terms = brightness.terms()
        self.assertEqual(terms["color_mode=brightness"], 1.0)
        self.assertEqual(terms["effect=Ocean*brightness"], 128 / 255)
        self.assertEqual(terms["out.white"], 0.0)
        for power, suffix in ((1, ""), (2, "^2"), (3, "^3")):
            key = f"color_mode=brightness*brightness{suffix}"
            self.assertAlmostEqual(terms[key], (128 / 255) ** power)
            for other in (
                WIZLight(True, 128, "rgbw", 255, 0, 0, 0, 0, ""),
                WIZLight(True, 128, "color_temp", 0, 0, 0, 0, 2700, ""),
                WIZLight(False, 0, "brightness", 0, 0, 0, 0, 0, ""),
            ):
                self.assertAlmostEqual(other.diff(brightness).terms[key], terms[key])
                self.assertAlmostEqual(brightness.diff(other).terms[key], -terms[key])

    def test_lux_sensors_are_reported_but_not_model_inputs(self):
        before = example_snapshot()
        after = later(before, 5, living_room_lux=95.0, office_lux=200.0, projector_on=True)
        local = before.diff(after).local_snapshot
        self.assertEqual(local.living_room_lux, 20.0)
        self.assertEqual(local.terms, {"projector_on": 1.0})

    def test_azimuth_takes_the_short_way_and_unknown_clouds_do_not_diff(self):
        before = example_snapshot()
        world = replace(before.world_snapshot, sun_azimuth=350.0)
        after = replace(world, sun_azimuth=10.0, cloud_coverage=None)
        diff = world.diff(after)
        self.assertAlmostEqual(diff.sun_azimuth, 20.0)
        self.assertIsNone(diff.cloud_coverage)
        self.assertFalse({"cloud_coverage", "cloud_missing", "daylight*clear"} & diff.terms.keys())


class TrainEvaluateTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "model.npz"
        self.database = Path(directory.name) / "history.sqlite3"
        database_path = patch("Technical.data_repository._DATABASE_PATH", self.database)
        database_path.start()
        self.addCleanup(database_path.stop)

    def test_each_evaluation_records_inputs_and_result_in_prediction_history(self):
        current = example_snapshot()
        desired = later(with_couch(current, brightness=255), 5, living_room_lux=120.0)
        TrainModel(current, desired, self.path)
        predictions = [
            Evaluate(current, desired, self.path),
            predict_lux(RLSModel(), current, desired),
        ]
        self.assertNotEqual(*predictions)
        with closing(sqlite3.connect(self.database)) as db:
            rows = db.execute(
                """SELECT current_light.brightness, desired_light.brightness,
                          p.predicted_living_room_lux
                   FROM predictions AS p
                   JOIN prediction_wled_lights AS current_light
                     ON current_light.snapshot_id = p.current_snapshot_id
                   JOIN prediction_wled_lights AS desired_light
                     ON desired_light.snapshot_id = p.desired_snapshot_id
                   WHERE current_light.source = 'Couch' AND desired_light.source = 'Couch'
                   ORDER BY p.id"""
            ).fetchall()
            self.assertEqual(rows, [(64, 255, lux) for lux in predictions])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0], 0)

    def test_gap_over_fifteen_minutes_does_not_train(self):
        before = example_snapshot()
        self.assertFalse(TrainModel(before, later(before, 16), self.path))
        self.assertFalse(TrainModel(before, later(before, -5), self.path))
        self.assertFalse(self.path.exists())
        self.assertTrue(TrainModel(before, later(before, 15), self.path))
        self.assertEqual(RLSModel.load(self.path).updates, 1)

    def test_nonfinite_estimate_is_rejected_before_recording_a_prediction(self):
        snapshot = example_snapshot()
        with patch.object(RLSModel, "predict", return_value=float("inf")):
            with self.assertRaisesRegex(ValueError, "non-finite"):
                predict_lux(RLSModel(), snapshot, snapshot)
        self.assertFalse(self.database.exists())

    def test_same_pair_trains_only_once(self):
        before = example_snapshot()
        after = later(before, 5, living_room_lux=80.0)
        self.assertTrue(TrainModel(before, after, self.path))
        self.assertFalse(TrainModel(before, after, self.path))
        self.assertEqual(RLSModel.load(self.path).updates, 1)

    def test_untrained_model_and_unchanged_state_predict_current_lux(self):
        current = example_snapshot()
        brighter = with_couch(current, brightness=255)
        self.assertEqual(Evaluate(current, brighter, self.path), 75.0)
        TrainModel(current, later(brighter, 5, living_room_lux=120.0), self.path)
        self.assertEqual(Evaluate(current, current, self.path), 75.0)

    def test_learns_the_effect_of_a_switch(self):
        rng = np.random.default_rng(0)
        dim = with_couch(example_snapshot(), brightness=64)
        state, lux = dim, 75.0
        for _ in range(60):
            bright = bool(rng.integers(2))
            target = 115.0 if bright else 75.0
            following = later(
                with_couch(state, brightness=255 if bright else 64),
                5,
                living_room_lux=target + rng.normal(0, 2),
            )
            TrainModel(state, following, self.path)
            state, lux = following, target
        current = replace(dim, local_snapshot=replace(dim.local_snapshot, living_room_lux=75.0))
        prediction = Evaluate(current, with_couch(current, brightness=255), self.path)
        self.assertAlmostEqual(prediction, 115.0, delta=3.0)


class RLSModelTest(unittest.TestCase):
    def test_matches_batch_ridge_regression(self):
        rng = np.random.default_rng(1)
        inputs = rng.normal(size=(200, 6))
        targets = inputs @ rng.normal(size=6) + rng.normal(0, 0.1, size=200)
        model = RLSModel()
        for row, target in zip(inputs, targets):
            model.update({f"x{column}": value for column, value in enumerate(row)}, target)
        ridge = np.linalg.solve(
            inputs.T @ inputs + np.eye(6) / PRIOR_VARIANCE, inputs.T @ targets
        )
        np.testing.assert_allclose(model.weights, ridge, rtol=1e-6)

    def test_save_and_load_round_trip(self):
        model = RLSModel()
        model.update({"a": 1.0, "b": 2.0}, 3.0)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "model.npz"
            model.save(path)
            loaded = RLSModel.load(path)
        self.assertEqual(loaded.names, model.names)
        self.assertEqual(loaded.updates, 1)
        self.assertEqual(loaded.predict({"a": 1.0, "b": 2.0}), model.predict({"a": 1.0, "b": 2.0}))


if __name__ == "__main__":
    unittest.main()
