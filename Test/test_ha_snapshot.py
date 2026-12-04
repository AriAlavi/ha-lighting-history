import json
import sqlite3
import unittest
from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from API.contract import CONTRACT
from API.ha_snapshot import HomeAssistantSnapshotFromJSON
from Data.ha_snapshot import HistoricalSnapshot
from Data.lights import WIZLight, WLEDLight, WLEDLightSource, WizLightSource
from Data.local_state import LocalSnapshot
from Data.world_state import WorldSnapshot
from Technical.data_repository import repository


EXAMPLE = json.dumps(CONTRACT["examples"][0]["state"])


@contextmanager
def temporary_database():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "history.sqlite3"
        with patch("Technical.data_repository._DATABASE_PATH", path):
            yield path


def remove_prediction_tables(db):
    db.execute("DROP TABLE predictions")
    db.execute("DROP TABLE prediction_wiz_lights")
    db.execute("DROP TABLE prediction_wled_lights")
    db.execute("DROP TABLE prediction_snapshots")


class SnapshotContractTest(unittest.TestCase):
    def setUp(self):
        gateway = patch("Technical.cloud_coverage_gateway.CloudCoverageGateway.get_cloud_coverage", return_value=62.0)
        self.coverage = gateway.start()
        self.addCleanup(gateway.stop)

    def test_example_builds_typed_snapshot(self):
        snapshot = HomeAssistantSnapshotFromJSON(EXAMPLE)
        self.assertIsInstance(snapshot.world_snapshot, WorldSnapshot)
        self.assertEqual(snapshot.world_snapshot.cloud_coverage, 62.0)
        self.assertEqual(snapshot.local_snapshot, LocalSnapshot(True, False, 240.5, 75.0))
        self.assertIsInstance(snapshot.local_snapshot.living_room_lux, float)
        self.assertEqual(set(snapshot.wiz_lights), set(WizLightSource))
        self.assertEqual(set(snapshot.wled_lights), set(WLEDLightSource))
        self.assertTrue(all(isinstance(key, WizLightSource) for key in snapshot.wiz_lights))
        self.assertTrue(all(isinstance(key, WLEDLightSource) for key in snapshot.wled_lights))
        self.assertEqual(snapshot.wiz_lights[WizLightSource.KITCHEN_1],
                         WIZLight(True, 200, "rgbw", 255, 100, 0, 0, 0, ""))
        self.assertEqual(snapshot.wled_lights[WLEDLightSource.BAR],
                         WLEDLight(True, 255, "Rainbow", 30, 100, 255, 64, 32, 0))
        self.assertIs(snapshot.wiz_lights[WizLightSource.KITCHEN_2].enabled, False)
        self.assertIs(snapshot.wled_lights[WLEDLightSource.SUS].enabled, False)

    def test_stale_light_fields_are_zeroed(self):
        payload = json.loads(EXAMPLE)
        wiz, wled = payload["wiz_lights"], payload["wled_lights"]
        wiz["Kitchen 1"].update(color_mode="color_temp", effect="Ocean")
        wiz["Kitchen 2"]["effect"] = "Ocean"
        wled["Lower Cabinet"]["enabled"] = False
        wled["Couch"]["brightness"] = 0
        snapshot = HomeAssistantSnapshotFromJSON(json.dumps(payload))

        # A lit WiZ light keeps only the fields of its active color mode.
        self.assertEqual(snapshot.wiz_lights[WizLightSource.KITCHEN_1],
                         WIZLight(True, 200, "color_temp", 0, 0, 0, 0, 2700, "Ocean"))
        # An off light keeps only `enabled` and, for WiZ, `color_mode`.
        self.assertEqual(snapshot.wiz_lights[WizLightSource.KITCHEN_2],
                         WIZLight(False, 0, "color_temp", 0, 0, 0, 0, 0, ""))
        self.assertEqual(snapshot.wled_lights[WLEDLightSource.LOWER_CABINET],
                         WLEDLight(False, 0, "", 0, 0, 0, 0, 0, 0))
        # Brightness 0 emits nothing even while enabled.
        self.assertEqual(snapshot.wled_lights[WLEDLightSource.COUCH],
                         WLEDLight(True, 0, "", 0, 0, 0, 0, 0, 0))
        # The static pattern ignores speed and intensity.
        self.assertEqual(snapshot.wled_lights[WLEDLightSource.OFFICE],
                         WLEDLight(True, 180, "Solid", 0, 0, 0, 0, 0, 255))
        # An animated pattern keeps them.
        self.assertEqual(snapshot.wled_lights[WLEDLightSource.BAR],
                         WLEDLight(True, 255, "Rainbow", 30, 100, 255, 64, 32, 0))

    def test_brightness_mode_normalizes_and_round_trips(self):
        for enabled, brightness, effect in (
            (True, 128, "Ocean"), (True, 255, ""),
            (False, 128, "Ocean"), (True, 0, "Ocean"),
        ):
            with self.subTest(enabled=enabled, brightness=brightness, effect=effect):
                payload = json.loads(EXAMPLE)
                payload["wiz_lights"]["Kitchen 1"].update(
                    enabled=enabled, brightness=brightness,
                    color_mode="brightness", effect=effect,
                )
                snapshot = HomeAssistantSnapshotFromJSON(json.dumps(payload))
                level = brightness if enabled else 0
                self.assertEqual(snapshot.wiz_lights[WizLightSource.KITCHEN_1],
                                 WIZLight(enabled, level, "brightness", 0, 0, 0, 0, 0,
                                          effect if level else ""))
                with temporary_database():
                    repository.save_snapshot(snapshot)
                    self.assertEqual(repository.get_last_snapshot(timedelta(minutes=5)).data,
                                     snapshot)

    def test_lux_readings_are_saved_with_each_snapshot(self):
        payload = json.loads(EXAMPLE)
        readings = [(0, 12.75), (83.5, 0)]
        with temporary_database() as path:
            for office_lux, living_room_lux in readings:
                payload["local_snapshot"].update(office_lux=office_lux, living_room_lux=living_room_lux)
                repository.save_snapshot(HomeAssistantSnapshotFromJSON(json.dumps(payload)))
            with closing(sqlite3.connect(path)) as db:
                rows = db.execute("SELECT office_lux, living_room_lux FROM snapshots ORDER BY id")
                self.assertEqual(rows.fetchall(), readings)

    def test_last_snapshot_uses_capture_time_and_includes_the_age_limit(self):
        # Chicago's fall-back hour repeats with two different offsets.
        captured = datetime.fromisoformat("2026-11-01T01:00:00.000002-06:00")
        max_age = timedelta(minutes=5)
        snapshot = HomeAssistantSnapshotFromJSON(EXAMPLE)
        latest = replace(snapshot, world_snapshot=replace(snapshot.world_snapshot, local_datetime=captured))
        with temporary_database(), patch("Technical.data_repository.datetime", wraps=datetime) as clock:
            clock.now.return_value = captured.astimezone(UTC) + max_age
            self.assertIsNone(repository.get_last_snapshot(max_age))
            repository.save_snapshot(latest)
            for timestamp in (
                datetime.fromisoformat("2026-11-01T01:59:59.999999-05:00"),
                captured - timedelta(microseconds=1),
                captured + timedelta(hours=1),
            ):
                repository.save_snapshot(replace(
                    latest, world_snapshot=replace(latest.world_snapshot, local_datetime=timestamp),
                    wiz_lights={}, wled_lights={},
                ))
            self.assertEqual(repository.get_last_snapshot(max_age), HistoricalSnapshot(captured, latest))
            self.assertIsNone(repository.get_last_snapshot(max_age - timedelta(microseconds=1)))

    def test_cloud_coverage_migrates_and_persists(self):
        with temporary_database() as path:
            repository.save_snapshot(HomeAssistantSnapshotFromJSON(EXAMPLE))
            with closing(sqlite3.connect(path)) as db, db:
                remove_prediction_tables(db)
                db.execute("ALTER TABLE snapshots DROP COLUMN cloud_coverage")
                db.execute("PRAGMA user_version = 2")
            for coverage in (0.0, None, 62.5):
                self.coverage.return_value = coverage
                repository.save_snapshot(HomeAssistantSnapshotFromJSON(EXAMPLE))
            with closing(sqlite3.connect(path)) as db:
                rows = db.execute("SELECT cloud_coverage FROM snapshots ORDER BY id")
                self.assertEqual(rows.fetchall(), [(None,), (0.0,), (None,), (62.5,)])

    def test_first_prediction_upgrades_existing_snapshot_history(self):
        snapshot = HomeAssistantSnapshotFromJSON(EXAMPLE)
        with temporary_database() as path:
            repository.save_snapshot(snapshot)
            with closing(sqlite3.connect(path)) as db, db:
                remove_prediction_tables(db)
                db.execute("PRAGMA user_version = 3")
            repository.save_prediction(snapshot, snapshot, 75.0)
            self.assertEqual(repository.get_last_snapshot(timedelta(minutes=5)).data, snapshot)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT predicted_living_room_lux FROM predictions").fetchall(),
                                 [(75.0,)])

    def test_json_predictions_migrate_to_relational_rows(self):
        snapshot = HomeAssistantSnapshotFromJSON(EXAMPLE)
        current = asdict(snapshot)
        captured_at = snapshot.world_snapshot.local_datetime.isoformat()
        current["world_snapshot"]["local_datetime"] = captured_at
        desired = deepcopy(current)
        desired["world_snapshot"]["cloud_coverage"] = None
        desired["wiz_lights"]["Kitchen 1"]["brighttness"] = 175
        with temporary_database() as path:
            repository.save_snapshot(snapshot)
            with closing(sqlite3.connect(path)) as db, db:
                remove_prediction_tables(db)
                db.execute("""CREATE TABLE predictions (
                    id INTEGER PRIMARY KEY, evaluated_at TEXT NOT NULL, current_state TEXT NOT NULL,
                    desired_state TEXT NOT NULL, predicted_living_room_lux REAL NOT NULL)""")
                db.execute("INSERT INTO predictions VALUES (42, ?, ?, ?, 95.5)",
                           (captured_at, json.dumps(current), json.dumps(desired)))
                db.execute("PRAGMA user_version = 4")

            self.assertEqual(repository.get_last_snapshot(timedelta(minutes=5)).data, snapshot)
            with closing(sqlite3.connect(path)) as db:
                rows = db.execute("""
                    SELECT p.id, p.evaluated_at, p.predicted_living_room_lux,
                           c.local_datetime, c.cloud_coverage, d.cloud_coverage,
                           first_light.brightness, second_light.brightness
                    FROM predictions p
                    JOIN prediction_snapshots c ON c.id = p.current_snapshot_id
                    JOIN prediction_snapshots d ON d.id = p.desired_snapshot_id
                    JOIN prediction_wiz_lights first_light ON first_light.snapshot_id = c.id
                    JOIN prediction_wiz_lights second_light ON second_light.snapshot_id = d.id
                    WHERE first_light.source = 'Kitchen 1' AND second_light.source = 'Kitchen 1'
                """).fetchall()
                self.assertEqual(rows, [(42, captured_at, 95.5, captured_at, 62.0, None, 200, 175)])
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    @patch("API.ha_snapshot.BuildWorldSnapshot")
    def test_every_example_key_is_required(self, build_world):
        payload = json.loads(EXAMPLE)

        def check_keys(obj, path):
            for key, value in obj.items():
                with self.subTest(path=(*path, key)):
                    incomplete = deepcopy(payload)
                    parent = incomplete
                    for part in path:
                        parent = parent[part]
                    del parent[key]
                    with self.assertRaises(ValueError):
                        HomeAssistantSnapshotFromJSON(json.dumps(incomplete))
                if isinstance(value, dict):
                    check_keys(value, (*path, key))

        check_keys(payload, ())
        build_world.assert_not_called()

    def test_rejects_unknown_keys_and_invalid_values(self):
        for path, key, value in [
            ((), "world_snapshot", {}),
            (("wiz_lights",), "Kitchen 3", {}),
            (("local_snapshot",), "projector_on", 1),
            (("local_snapshot",), "office_lux", -1),
            (("local_snapshot",), "office_lux", True),
            (("local_snapshot",), "living_room_lux", "12.5"),
            (("wiz_lights", "Kitchen 2"), "enabled", "false"),
            (("wled_lights", "Office"), "enabled", 1),
            (("wled_lights", "SUS"), "r_color", -1),
            (("wled_lights", "SUS"), "g_color", 256),
            (("wled_lights", "SUS"), "b_color", 2.5),
            (("wled_lights", "SUS"), "w_color", True),
            (("wiz_lights", "Kitchen 2"), "color_mode", "rgb"),
            (("wiz_lights", "Kitchen 1"), "effect", None),
            (("wiz_lights", "Kitchen 1"), "r_color", 256),
            (("wled_lights", "Office"), "brightness", False),
            (("wled_lights", "Office"), "speed", -1),
            (("wled_lights", "Office"), "intensity", 100.5),
        ]:
            with self.subTest(path=path, key=key, value=value):
                payload = json.loads(EXAMPLE)
                parent = payload
                for part in path:
                    parent = parent[part]
                parent[key] = value
                with self.assertRaises(ValueError):
                    HomeAssistantSnapshotFromJSON(json.dumps(payload))
