import unittest

import pandas as pd

from lotacor.ais.restrictions import (
    RESTRICTION_LAYERS,
    aggregate_event_cells,
    event_cells_geojson,
    fetch_azores_eez,
    fetch_portugal_land,
    fetch_restriction_areas,
    filter_cells_by_intensity,
    polygon_rings,
)


class AISRestrictionTests(unittest.TestCase):
    def test_aggregation_excludes_cells_with_single_event(self):
        events = pd.DataFrame({
            "event_id": ["a", "b", "c"],
            "latitude": [38.01, 38.02, 39.01],
            "longitude": [-28.01, -28.02, -29.01],
            "fishing_hours": [1.0, 2.0, 4.0],
        })

        cells = aggregate_event_cells(events, cell_size=0.1, minimum_events=2)

        self.assertEqual(len(cells), 1)
        self.assertEqual(cells.iloc[0]["eventos"], 2)
        self.assertEqual(cells.iloc[0]["horas_de_pesca"], 3.0)

    def test_aggregation_uses_event_count_when_hours_are_unavailable(self):
        events = pd.DataFrame({
            "event_id": ["a", "b"],
            "latitude": [38.01, 38.02],
            "longitude": [-28.01, -28.02],
        })

        cells = aggregate_event_cells(events, cell_size=0.1, minimum_events=2)

        self.assertEqual(cells.iloc[0]["eventos"], 2)
        self.assertNotIn("horas_de_pesca", cells.columns)


    def test_filter_cells_masks_intensity_below_one(self):
        cells = pd.DataFrame({
            "intensidade": [0.0, 0.5, 1.0, 2.5],
            "eventos": [2, 3, 4, 5],
        })

        result = filter_cells_by_intensity(cells, minimum_intensity=1.0)

        self.assertEqual(result["intensidade"].tolist(), [1.0, 2.5])

    def test_event_cells_geojson_creates_vector_cell_polygons(self):
        cells = pd.DataFrame({
            "latitude": [38.0],
            "longitude": [-28.0],
            "eventos": [8],
            "intensidade": [8.0],
        })

        result = event_cells_geojson(cells, cell_size=0.1)
        feature = result["features"][0]

        self.assertEqual(result["type"], "FeatureCollection")
        self.assertEqual(feature["id"], "0")
        self.assertEqual(feature["properties"]["eventos"], 8)
        self.assertEqual(feature["geometry"]["type"], "Polygon")
        self.assertEqual(
            feature["geometry"]["coordinates"][0][0],
            [-28.05, 37.95],
        )

    def test_fetch_restriction_areas_tags_features_with_layer_metadata(self):
        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "features": [{
                        "type": "Feature",
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]],
                        },
                        "properties": {"OBJECTID": 1},
                    }]
                }

        class FakeSession:
            def __init__(self):
                self.calls = []

            def get(self, url, params, timeout):
                self.calls.append((url, params, timeout))
                return FakeResponse()

        session = FakeSession()
        result = fetch_restriction_areas(session=session)

        self.assertEqual(len(result["features"]), len(RESTRICTION_LAYERS))
        self.assertEqual(
            result["features"][0]["properties"]["adamastus_layer"],
            "restricoes_pesca",
        )
        self.assertEqual(len(session.calls), len(RESTRICTION_LAYERS))


    def test_fetch_azores_eez_requests_marine_regions_feature(self):
        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "features": [{
                        "type": "Feature",
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]],
                        },
                        "properties": {"MRGID": 8361},
                    }]
                }

        class FakeSession:
            def get(self, url, params, timeout):
                self.url = url
                self.params = params
                return FakeResponse()

        session = FakeSession()
        result = fetch_azores_eez(session=session)

        self.assertEqual(len(result["features"]), 1)
        self.assertEqual(
            session.url,
            "https://geo.vliz.be/geoserver/MarineRegions/wfs",
        )
        self.assertEqual(session.params["version"], "1.0.0")
        self.assertEqual(session.params["typeName"], "eez")
        self.assertEqual(session.params["cql_filter"], "mrgid=8361")
        self.assertEqual(
            session.params["outputformat"],
            "application/json",
        )

    def test_fetch_portugal_land_returns_land_features(self):
        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "features": [{
                        "type": "Feature",
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]],
                        },
                        "properties": {"COUNTRY": "Portugal"},
                    }]
                }

        class FakeSession:
            def get(self, url, params, timeout):
                self.url = url
                self.params = params
                return FakeResponse()

        session = FakeSession()
        result = fetch_portugal_land(session=session)

        self.assertEqual(len(result["features"]), 1)
        self.assertEqual(
            result["features"][0]["properties"]["COUNTRY"],
            "Portugal",
        )
        self.assertEqual(session.params["where"], "COUNTRY='Portugal'")
        self.assertEqual(session.params["outSR"], "4326")

    def test_polygon_rings_supports_polygon_and_multipolygon(self):
        polygon = {
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]],
            }
        }
        multipolygon = {
            "geometry": {
                "type": "MultiPolygon",
                "coordinates": [
                    [[[0, 0], [1, 0], [1, 1], [0, 0]]],
                    [[[2, 2], [3, 2], [3, 3], [2, 2]]],
                ],
            }
        }

        self.assertEqual(len(list(polygon_rings(polygon))), 1)
        self.assertEqual(len(list(polygon_rings(multipolygon))), 2)


if __name__ == "__main__":
    unittest.main()
