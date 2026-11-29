"""SQLite storage for Global Fishing Watch vessel and event data."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import DATABASE_PATH


def _connect(db_path: Path = DATABASE_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(db_path), timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialise_ais_database(db_path: Path = DATABASE_PATH) -> None:
    """Create AIS tables without changing existing LOTAÇOR tables."""
    with _connect(db_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS ais_vessels (
                gfw_vessel_id TEXT PRIMARY KEY,
                vessel_name TEXT,
                flag TEXT,
                vessel_type TEXT,
                gear_type TEXT,
                imo TEXT,
                mmsi TEXT,
                call_sign TEXT,
                identity_updated_at TEXT NOT NULL,
                raw_json TEXT
            );

            CREATE TABLE IF NOT EXISTS ais_fishing_events (
                event_id TEXT PRIMARY KEY,
                gfw_vessel_id TEXT,
                event_type TEXT NOT NULL,
                event_start TEXT,
                event_end TEXT,
                latitude REAL,
                longitude REAL,
                fishing_hours REAL,
                dataset TEXT NOT NULL,
                raw_json TEXT NOT NULL,
                first_collected_at TEXT NOT NULL,
                last_collected_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ais_event_cohorts (
                event_id TEXT NOT NULL,
                cohort TEXT NOT NULL CHECK (
                    cohort IN ('azores_eez', 'azorean_fleet')
                ),
                region_dataset TEXT,
                region_id TEXT,
                collected_at TEXT NOT NULL,
                PRIMARY KEY (event_id, cohort),
                FOREIGN KEY (event_id)
                    REFERENCES ais_fishing_events(event_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS ais_fleet_membership (
                gfw_vessel_id TEXT PRIMARY KEY,
                vessel_name TEXT,
                mmsi TEXT,
                imo TEXT,
                source TEXT NOT NULL,
                source_url TEXT,
                notes TEXT,
                active INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ais_collection_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cohort TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                dataset TEXT NOT NULL,
                status TEXT NOT NULL,
                event_count INTEGER NOT NULL DEFAULT 0,
                vessel_count INTEGER NOT NULL DEFAULT 0,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                error TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_ais_events_vessel
                ON ais_fishing_events(gfw_vessel_id);
            CREATE INDEX IF NOT EXISTS idx_ais_events_start
                ON ais_fishing_events(event_start);
            CREATE INDEX IF NOT EXISTS idx_ais_cohorts_cohort
                ON ais_event_cohorts(cohort);
            CREATE INDEX IF NOT EXISTS idx_ais_fleet_active
                ON ais_fleet_membership(active);
            """
        )


def upsert_fleet_members(
    records: list[dict[str, Any]], db_path: Path = DATABASE_PATH
) -> int:
    """Load verified Azorean fleet identifiers from the curated CSV."""
    now = datetime.now(timezone.utc).isoformat()
    rows = []

    for record in records:
        vessel_id = str(record.get("gfw_vessel_id", "")).strip()
        source = str(record.get("source", "")).strip()
        if not vessel_id or not source:
            continue
        rows.append((
            vessel_id,
            record.get("vessel_name") or None,
            record.get("mmsi") or None,
            record.get("imo") or None,
            source,
            record.get("source_url") or None,
            record.get("notes") or None,
            int(str(record.get("active", "1")).strip().lower() not in {
                "0", "false", "no", "nao", "não"
            }),
            now,
        ))

    with _connect(db_path) as connection:
        connection.executemany(
            """
            INSERT INTO ais_fleet_membership (
                gfw_vessel_id, vessel_name, mmsi, imo, source, source_url,
                notes, active, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(gfw_vessel_id) DO UPDATE SET
                vessel_name = excluded.vessel_name,
                mmsi = excluded.mmsi,
                imo = excluded.imo,
                source = excluded.source,
                source_url = excluded.source_url,
                notes = excluded.notes,
                active = excluded.active,
                updated_at = excluded.updated_at
            """,
            rows,
        )
    return len(rows)


def get_active_fleet_ids(db_path: Path = DATABASE_PATH) -> list[str]:
    with _connect(db_path) as connection:
        rows = connection.execute(
            "SELECT gfw_vessel_id FROM ais_fleet_membership WHERE active = 1"
        ).fetchall()
    return [row[0] for row in rows]


def save_events(
    events: list[dict[str, Any]],
    cohort: str,
    dataset: str,
    region_id: str | None = None,
    db_path: Path = DATABASE_PATH,
) -> tuple[int, int]:
    """Upsert event payloads and their cohort membership."""
    now = datetime.now(timezone.utc).isoformat()
    vessel_ids: set[str] = set()

    with _connect(db_path) as connection:
        for event in events:
            event_id = event.get("id")
            if not event_id:
                continue

            vessel = event.get("vessel") or {}
            vessel_id = vessel.get("id") if isinstance(vessel, dict) else None
            if vessel_id:
                vessel_ids.add(str(vessel_id))

            position = event.get("position") or {}
            if not isinstance(position, dict):
                position = {}
            fishing = event.get("fishing") or {}
            if not isinstance(fishing, dict):
                fishing = {}

            fishing_hours = None
            for key in ("hours", "fishing_hours", "duration_hours"):
                value = fishing.get(key)
                if value is not None:
                    try:
                        fishing_hours = float(value)
                    except (TypeError, ValueError):
                        pass
                    break

            connection.execute(
                """
                INSERT INTO ais_fishing_events (
                    event_id, gfw_vessel_id, event_type, event_start, event_end,
                    latitude, longitude, fishing_hours, dataset, raw_json,
                    first_collected_at, last_collected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET
                    gfw_vessel_id = excluded.gfw_vessel_id,
                    event_type = excluded.event_type,
                    event_start = excluded.event_start,
                    event_end = excluded.event_end,
                    latitude = excluded.latitude,
                    longitude = excluded.longitude,
                    fishing_hours = excluded.fishing_hours,
                    dataset = excluded.dataset,
                    raw_json = excluded.raw_json,
                    last_collected_at = excluded.last_collected_at
                """,
                (
                    str(event_id), str(vessel_id) if vessel_id else None,
                    str(event.get("type") or "fishing"),
                    str(event.get("start")) if event.get("start") else None,
                    str(event.get("end")) if event.get("end") else None,
                    position.get("lat"), position.get("lon"), fishing_hours,
                    dataset, json.dumps(event, ensure_ascii=False, default=str), now, now,
                ),
            )
            connection.execute(
                """
                INSERT INTO ais_event_cohorts (
                    event_id, cohort, region_dataset, region_id, collected_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(event_id, cohort) DO UPDATE SET
                    region_dataset = excluded.region_dataset,
                    region_id = excluded.region_id,
                    collected_at = excluded.collected_at
                """,
                (str(event_id), cohort,
                 "public-eez-areas" if region_id else None, region_id, now),
            )

    return len(events), len(vessel_ids)


def save_vessels(vessels: list[dict[str, Any]], db_path: Path = DATABASE_PATH) -> int:
    """Store vessel identity records while retaining the complete API payload."""
    now = datetime.now(timezone.utc).isoformat()
    rows = []

    for vessel in vessels:
        if not isinstance(vessel, dict):
            continue
        vessel_id = vessel.get("id")
        if not vessel_id:
            self_reported = vessel.get("self_reported_info") or []
            if self_reported and isinstance(self_reported[0], dict):
                vessel_id = self_reported[0].get("id")
        if not vessel_id:
            continue

        self_reported = (
            vessel.get("self_reported_info")
            or vessel.get("selfReportedInfo")
            or []
        )
        identity = self_reported[-1] if self_reported else {}
        registry = (
            vessel.get("registry_info")
            or vessel.get("registryInfo")
            or []
        )
        registry_item = registry[-1] if registry else {}
        rows.append((
            str(vessel_id),
            identity.get("shipname") or identity.get("ship_name")
            or registry_item.get("shipname") or registry_item.get("ship_name"),
            identity.get("flag") or registry_item.get("flag"),
            identity.get("shiptype") or identity.get("type"),
            identity.get("geartype") or identity.get("gear_type")
            or (registry_item.get("geartypes") or [None])[-1],
            identity.get("imo") or registry_item.get("imo"),
            identity.get("ssvid") or identity.get("mmsi")
            or registry_item.get("ssvid"),
            identity.get("callsign") or identity.get("call_sign")
            or registry_item.get("callsign"),
            now, json.dumps(vessel, ensure_ascii=False, default=str),
        ))

    with _connect(db_path) as connection:
        connection.executemany(
            """
            INSERT INTO ais_vessels (
                gfw_vessel_id, vessel_name, flag, vessel_type, gear_type,
                imo, mmsi, call_sign, identity_updated_at, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(gfw_vessel_id) DO UPDATE SET
                vessel_name = COALESCE(excluded.vessel_name, ais_vessels.vessel_name),
                flag = COALESCE(excluded.flag, ais_vessels.flag),
                vessel_type = COALESCE(excluded.vessel_type, ais_vessels.vessel_type),
                gear_type = COALESCE(excluded.gear_type, ais_vessels.gear_type),
                imo = COALESCE(excluded.imo, ais_vessels.imo),
                mmsi = COALESCE(excluded.mmsi, ais_vessels.mmsi),
                call_sign = COALESCE(excluded.call_sign, ais_vessels.call_sign),
                identity_updated_at = excluded.identity_updated_at,
                raw_json = excluded.raw_json
            """,
            rows,
        )
    return len(rows)


def start_collection(
    cohort: str, start_date: str, end_date: str, dataset: str,
    db_path: Path = DATABASE_PATH,
) -> int:
    started_at = datetime.now(timezone.utc).isoformat()
    with _connect(db_path) as connection:
        cursor = connection.execute(
            """INSERT INTO ais_collection_log (
                cohort, start_date, end_date, dataset, status, started_at
            ) VALUES (?, ?, ?, ?, 'running', ?)""",
            (cohort, start_date, end_date, dataset, started_at),
        )
        return int(cursor.lastrowid)


def finish_collection(
    log_id: int, status: str, event_count: int = 0,
    vessel_count: int = 0, error: str | None = None,
    db_path: Path = DATABASE_PATH,
) -> None:
    completed_at = datetime.now(timezone.utc).isoformat()
    with _connect(db_path) as connection:
        connection.execute(
            """UPDATE ais_collection_log
               SET status = ?, event_count = ?, vessel_count = ?,
                   completed_at = ?, error = ?
               WHERE id = ?""",
            (status, event_count, vessel_count, completed_at, error, log_id),
        )
