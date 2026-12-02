import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from Data.ha_snapshot import HistoricalSnapshot, HomeAssistantSnapshot
from Data.lights import WIZLight, WLEDLight, WLEDLightSource, WizLightSource
from Data.local_state import LocalSnapshot
from Data.world_state import WorldSnapshot


_DATABASE_PATH = Path(__file__).resolve().parents[1] / "db.sqlite3"
_SCHEMA_VERSION = 5
_TablePrefix = Literal["", "prediction_"]


def _utc_time(stored_time: str) -> str:
    """Order ISO timestamps by instant across UTC offsets, preserving microseconds."""
    return datetime.fromisoformat(stored_time).astimezone(UTC).isoformat()


def _migrate(db: sqlite3.Connection) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == _SCHEMA_VERSION:
        return
    if version == 0:
        _create_snapshot_tables(db, "")
    elif version == 2:
        db.execute("ALTER TABLE snapshots ADD COLUMN cloud_coverage REAL")
    elif version == 4:
        db.execute("ALTER TABLE predictions RENAME TO predictions_v4")
    elif version != 3:
        raise ValueError(f"Unsupported lighting database schema version {version}")

    _create_snapshot_tables(db, "prediction_")
    db.execute("""
        CREATE TABLE predictions (
            id INTEGER PRIMARY KEY,
            evaluated_at TEXT NOT NULL,
            current_snapshot_id INTEGER NOT NULL REFERENCES prediction_snapshots(id),
            desired_snapshot_id INTEGER NOT NULL REFERENCES prediction_snapshots(id),
            predicted_living_room_lux REAL NOT NULL
        )
    """)
    if version == 4:
        for row_id, evaluated_at, current, desired, lux in db.execute(
            """SELECT id, evaluated_at, current_state, desired_state, predicted_living_room_lux
               FROM predictions_v4"""
        ):
            _insert_prediction(db, _decode_v4_snapshot(current), _decode_v4_snapshot(desired),
                               lux, evaluated_at, row_id)
        db.execute("DROP TABLE predictions_v4")
    db.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")


def _create_snapshot_tables(db: sqlite3.Connection, prefix: _TablePrefix) -> None:
    db.execute(f"""
        CREATE TABLE {prefix}snapshots (
            id INTEGER PRIMARY KEY,
            local_datetime TEXT NOT NULL,
            sun_elevation REAL NOT NULL,
            sun_azimuth REAL NOT NULL,
            apartment_sunlight INTEGER NOT NULL,
            projector_on INTEGER NOT NULL,
            office_lux REAL NOT NULL,
            living_room_lux REAL NOT NULL,
            cloud_coverage REAL
        )
    """)
    db.execute(f"""
        CREATE TABLE {prefix}wiz_lights (
            snapshot_id INTEGER NOT NULL REFERENCES {prefix}snapshots(id),
            source TEXT NOT NULL,
            enabled INTEGER NOT NULL,
            brightness INTEGER NOT NULL,
            color_mode TEXT NOT NULL,
            r_color INTEGER NOT NULL,
            g_color INTEGER NOT NULL,
            b_color INTEGER NOT NULL,
            w_color INTEGER NOT NULL,
            color_temp_kelvin INTEGER NOT NULL,
            effect TEXT NOT NULL,
            PRIMARY KEY (snapshot_id, source)
        )
    """)
    db.execute(f"""
        CREATE TABLE {prefix}wled_lights (
            snapshot_id INTEGER NOT NULL REFERENCES {prefix}snapshots(id),
            source TEXT NOT NULL,
            enabled INTEGER NOT NULL,
            brightness INTEGER NOT NULL,
            pattern TEXT NOT NULL,
            speed INTEGER NOT NULL,
            intensity INTEGER NOT NULL,
            r_color INTEGER NOT NULL,
            g_color INTEGER NOT NULL,
            b_color INTEGER NOT NULL,
            w_color INTEGER NOT NULL,
            PRIMARY KEY (snapshot_id, source)
        )
    """)


@contextmanager
def _write_transaction():
    with closing(sqlite3.connect(_DATABASE_PATH)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        # Acquire the write lock before checking the schema on concurrent first writes.
        db.execute("BEGIN IMMEDIATE")
        _migrate(db)
        yield db


def _decode_v4_snapshot(payload: str) -> HomeAssistantSnapshot:
    data = json.loads(payload)
    world = data["world_snapshot"]
    world["local_datetime"] = datetime.fromisoformat(world["local_datetime"])
    return HomeAssistantSnapshot(
        world_snapshot=WorldSnapshot(**world),
        local_snapshot=LocalSnapshot(**data["local_snapshot"]),
        wiz_lights={WizLightSource(k): WIZLight(**v) for k, v in data["wiz_lights"].items()},
        wled_lights={WLEDLightSource(k): WLEDLight(**v) for k, v in data["wled_lights"].items()},
    )


def _insert_prediction(
    db: sqlite3.Connection, current: HomeAssistantSnapshot, desired: HomeAssistantSnapshot,
    lux: float, evaluated_at: str, prediction_id: int | None = None,
) -> None:
    current_id = _insert_snapshot(db, current, "prediction_")
    desired_id = _insert_snapshot(db, desired, "prediction_")
    db.execute(
        """INSERT INTO predictions
           (id, evaluated_at, current_snapshot_id, desired_snapshot_id, predicted_living_room_lux)
           VALUES (?, ?, ?, ?, ?)""",
        (prediction_id, evaluated_at, current_id, desired_id, lux),
    )


def _insert_snapshot(
    db: sqlite3.Connection, snapshot: HomeAssistantSnapshot, prefix: _TablePrefix,
) -> int:
    world = snapshot.world_snapshot
    local = snapshot.local_snapshot
    snapshot_id = db.execute(
        f"""INSERT INTO {prefix}snapshots
           (local_datetime, sun_elevation, sun_azimuth, apartment_sunlight, projector_on,
            office_lux, living_room_lux, cloud_coverage)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (world.local_datetime.isoformat(), world.sun_elevation, world.sun_azimuth,
         local.apartment_sunlight, local.projector_on, local.office_lux, local.living_room_lux,
         world.cloud_coverage),
    ).lastrowid
    db.executemany(
        f"""INSERT INTO {prefix}wiz_lights
           (snapshot_id, source, enabled, brightness, color_mode, r_color, g_color,
            b_color, w_color, color_temp_kelvin, effect)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            (snapshot_id, source.value, light.enabled, light.brighttness, light.color_mode,
             light.r_color, light.g_color, light.b_color, light.w_color,
             light.color_temp_kelvin, light.effect)
            for source, light in snapshot.wiz_lights.items()
        ),
    )
    db.executemany(
        f"""INSERT INTO {prefix}wled_lights
           (snapshot_id, source, enabled, brightness, pattern, speed, intensity,
            r_color, g_color, b_color, w_color)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            (snapshot_id, source.value, light.enabled, light.brightness, light.pattern,
             light.speed, light.intensity, light.r_color, light.g_color,
             light.b_color, light.w_color)
            for source, light in snapshot.wled_lights.items()
        ),
    )
    return snapshot_id


class DataRepository:
    """Store lighting observations and local model predictions in the history database."""

    def save_prediction(
        self, current_state: HomeAssistantSnapshot, desired_state: HomeAssistantSnapshot,
        predicted_living_room_lux: float,
    ) -> None:
        """Append one evaluation and both input states to prediction history."""
        with _write_transaction() as db:
            _insert_prediction(db, current_state, desired_state, predicted_living_room_lux,
                               datetime.now(UTC).isoformat())

    def save_snapshot(self, snapshot: HomeAssistantSnapshot) -> None:
        """Append a snapshot and its lights in one transaction."""
        with _write_transaction() as db:
            _insert_snapshot(db, snapshot, "")

    def get_last_snapshot(self, max_age: timedelta | None = None) -> HistoricalSnapshot | None:
        """Return the latest observation as of now, optionally limiting its age."""
        with closing(sqlite3.connect(_DATABASE_PATH)) as db, db:
            if db.execute("PRAGMA user_version").fetchone()[0] != _SCHEMA_VERSION:
                db.execute("BEGIN IMMEDIATE")
                _migrate(db)
            else:
                db.execute("BEGIN")
            db.row_factory = sqlite3.Row
            db.create_function("utc_time", 1, _utc_time, deterministic=True)
            now = datetime.now(UTC)
            row = db.execute(
                """SELECT *, utc_time(local_datetime) AS captured_utc FROM snapshots
                   WHERE utc_time(local_datetime) <= ?
                   ORDER BY captured_utc DESC, id DESC LIMIT 1""",
                (now.isoformat(),),
            ).fetchone()
            if row is None:
                return None
            recorded_at = datetime.fromisoformat(row["local_datetime"])
            if max_age is not None and now - recorded_at > max_age:
                return None

            snapshot_id = row["id"]
            wiz_lights = {
                WizLightSource(light["source"]): WIZLight(
                    enabled=bool(light["enabled"]), brighttness=light["brightness"],
                    color_mode=light["color_mode"], r_color=light["r_color"],
                    g_color=light["g_color"], b_color=light["b_color"], w_color=light["w_color"],
                    color_temp_kelvin=light["color_temp_kelvin"], effect=light["effect"],
                )
                for light in db.execute("SELECT * FROM wiz_lights WHERE snapshot_id = ?", (snapshot_id,))
            }
            wled_lights = {
                WLEDLightSource(light["source"]): WLEDLight(
                    enabled=bool(light["enabled"]), brightness=light["brightness"],
                    pattern=light["pattern"], speed=light["speed"], intensity=light["intensity"],
                    r_color=light["r_color"], g_color=light["g_color"],
                    b_color=light["b_color"], w_color=light["w_color"],
                )
                for light in db.execute("SELECT * FROM wled_lights WHERE snapshot_id = ?", (snapshot_id,))
            }
            return HistoricalSnapshot(
                recorded_at=recorded_at,
                data=HomeAssistantSnapshot(
                    world_snapshot=WorldSnapshot(
                        local_datetime=recorded_at, sun_elevation=row["sun_elevation"],
                        sun_azimuth=row["sun_azimuth"], cloud_coverage=row["cloud_coverage"],
                    ),
                    local_snapshot=LocalSnapshot(
                        apartment_sunlight=bool(row["apartment_sunlight"]),
                        projector_on=bool(row["projector_on"]),
                        office_lux=row["office_lux"], living_room_lux=row["living_room_lux"],
                    ),
                    wiz_lights=wiz_lights,
                    wled_lights=wled_lights,
                ),
            )


repository = DataRepository()
