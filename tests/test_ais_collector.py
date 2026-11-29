import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lotacor.ais.gfw_collector import fetch_events, load_fleet_csv, resolve_fleet_members


class FakeSession:
    pass


class AISCollectorTests(unittest.TestCase):
    @patch("lotacor.ais.gfw_collector._request_json")
    @patch("lotacor.ais.gfw_collector.time.sleep")
    def test_fetch_events_follows_next_offset(self, sleep_mock, request_mock):
        request_mock.side_effect = [
            {"entries": [{"id": "event-1"}], "nextOffset": 1, "total": 2},
            {"entries": [{"id": "event-2"}], "nextOffset": None, "total": 2},
        ]
        events = fetch_events(
            FakeSession(), "2026-11-01", "2026-11-10", region_id="123"
        )
        self.assertEqual([item["id"] for item in events], ["event-1", "event-2"])
        self.assertEqual(request_mock.call_count, 2)
        self.assertEqual(request_mock.call_args_list[0].kwargs["params"]["offset"], 0)
        self.assertEqual(request_mock.call_args_list[1].kwargs["params"]["offset"], 1)

    @patch("lotacor.ais.gfw_collector._request_json")
    def test_fleet_identifier_requires_one_exact_self_reported_match(self, request_mock):
        request_mock.side_effect = [
            {"entries": [{"selfReportedInfo": [
                {"id": "gfw-1", "ssvid": "263000000"}
            ]}]},
            {"entries": [{"selfReportedInfo": [
                {"id": "gfw-2", "ssvid": "263000001"},
                {"id": "gfw-3", "ssvid": "263000001"},
            ]}]},
        ]
        records = [
            {"mmsi": "263000000", "source": "Official register"},
            {"mmsi": "263000001", "source": "Official register"},
        ]
        resolved = resolve_fleet_members(FakeSession(), records)
        self.assertEqual(len(resolved), 1)
        self.assertEqual(resolved[0]["gfw_vessel_id"], "gfw-1")

    def test_fleet_csv_requires_source_and_identifier_column(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "fleet.csv"
            path.write_text("mmsi,source\n263000000,Official register\n")
            records = load_fleet_csv(path)
        self.assertEqual(records[0]["mmsi"], "263000000")


if __name__ == "__main__":
    unittest.main()
