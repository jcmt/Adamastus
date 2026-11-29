import tempfile
import unittest
from pathlib import Path

from lotacor.ais.database import (
    get_active_fleet_ids,
    initialise_ais_database,
    save_events,
    save_vessels,
    upsert_fleet_members,
)


class AISDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "ais-test.db"
        initialise_ais_database(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_initialise_creates_ais_tables(self):
        import sqlite3

        with sqlite3.connect(self.db_path) as connection:
            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        self.assertTrue({
            "ais_vessels", "ais_fishing_events", "ais_event_cohorts",
            "ais_fleet_membership", "ais_collection_log",
        }.issubset(tables))

    def test_ais_initialisation_preserves_existing_lotacor_tables(self):
        import sqlite3

        with sqlite3.connect(self.db_path) as connection:
            connection.execute("CREATE TABLE observations (id INTEGER PRIMARY KEY)")
            connection.execute("INSERT INTO observations (id) VALUES (42)")
        initialise_ais_database(self.db_path)
        with sqlite3.connect(self.db_path) as connection:
            row = connection.execute("SELECT id FROM observations").fetchone()
        self.assertEqual(row[0], 42)

    def test_event_upsert_and_multiple_cohort_memberships(self):
        event = {
            "id": "event-1",
            "type": "fishing",
            "start": "2026-11-01T10:00:00Z",
            "end": "2026-11-01T12:00:00Z",
            "position": {"lat": "38.0", "lon": "-28.0"},
            "vessel": {"id": "gfw-vessel-1"},
            "fishing": {"hours": 2.0},
        }
        save_events([event], "azores_eez", "test-dataset", "123", self.db_path)
        save_events([event], "azorean_fleet", "test-dataset", None, self.db_path)
        save_events([event], "azores_eez", "test-dataset", "123", self.db_path)

        import sqlite3
        with sqlite3.connect(self.db_path) as connection:
            event_count = connection.execute(
                "SELECT COUNT(*) FROM ais_fishing_events"
            ).fetchone()[0]
            cohort_count = connection.execute(
                "SELECT COUNT(*) FROM ais_event_cohorts"
            ).fetchone()[0]
            hours = connection.execute(
                "SELECT fishing_hours FROM ais_fishing_events"
            ).fetchone()[0]
        self.assertEqual(event_count, 1)
        self.assertEqual(cohort_count, 2)
        self.assertEqual(hours, 2.0)

    def test_fleet_membership_requires_source_and_gfw_id(self):
        records = [
            {"gfw_vessel_id": "gfw-1", "source": "Official fleet register"},
            {"gfw_vessel_id": "", "source": "Official fleet register"},
            {"gfw_vessel_id": "gfw-2", "source": ""},
        ]
        self.assertEqual(upsert_fleet_members(records, self.db_path), 1)
        self.assertEqual(get_active_fleet_ids(self.db_path), ["gfw-1"])

    def test_vessel_identity_upsert(self):
        vessel = {
            "id": "gfw-1",
            "self_reported_info": [{
                "shipname": "TEST VESSEL",
                "flag": "PRT",
                "imo": "1234567",
                "ssvid": "263000000",
                "callsign": "ABC123",
            }],
            "registry_info": [],
        }
        self.assertEqual(save_vessels([vessel], self.db_path), 1)
        import sqlite3
        with sqlite3.connect(self.db_path) as connection:
            row = connection.execute(
                "SELECT vessel_name, flag, imo, mmsi FROM ais_vessels"
            ).fetchone()
        self.assertEqual(row, ("TEST VESSEL", "PRT", "1234567", "263000000"))


if __name__ == "__main__":
    unittest.main()
