"""Retrieve and prepare mapped fishing-restriction areas in the Azores."""

from __future__ import annotations

from typing import Any

import requests

PORTUGAL_LAND_LAYER = (
    "https://services1.arcgis.com/0EOqWPtpCmgQr2ay/ArcGIS/rest/services/"
    "World_Countries/FeatureServer/0/query"
)

ARCGIS_FEATURE_SERVER = (
    "https://services1.arcgis.com/4TXrdeWh0RyCqPgB/ArcGIS/rest/services/"
    "Azores_Blue_Prosperity_Vectors_v2/FeatureServer"
)

RESTRICTION_LAYERS = {
    231: {
        "key": "restricoes_pesca",
        "label": "Áreas cartografadas como restrição à pesca",
        "source": "Blue Azores – Azores Blue Prosperity Vectors v2",
        "source_url": ARCGIS_FEATURE_SERVER,
        "colour": "#D1495B",
        "fill": "rgba(209, 73, 91, 0.10)",
    },
    224: {
        "key": "regulamentos_santa_maria",
        "label": "Regulamentos de pesca – Santa Maria",
        "source": "Blue Azores – Azores Blue Prosperity Vectors v2",
        "source_url": ARCGIS_FEATURE_SERVER,
        "colour": "#F28E2B",
        "fill": "rgba(242, 142, 43, 0.10)",
    },
    234: {
        "key": "parque_marinho",
        "label": "Parque Marinho dos Açores",
        "source": "Blue Azores – Azores Blue Prosperity Vectors v2",
        "source_url": ARCGIS_FEATURE_SERVER,
        "colour": "#59A14F",
        "fill": "rgba(89, 161, 79, 0.08)",
    },
}


def fetch_restriction_areas(
    session: requests.Session | None = None,
    timeout: int = 45,
) -> dict[str, Any]:
    """Fetch mapped restriction and marine-park polygons as GeoJSON.

    The source layer is a planning GIS dataset. Its polygons are displayed as
    mapped areas, not treated as a definitive legal interpretation of fishing
    permissions.
    """
    session = session or requests.Session()
    features: list[dict[str, Any]] = []

    for layer_id, metadata in RESTRICTION_LAYERS.items():
        url = f"{ARCGIS_FEATURE_SERVER}/{layer_id}/query"
        offset = 0

        while True:
            response = session.get(
                url,
                params={
                    "where": "1=1",
                    "outFields": "*",
                    "returnGeometry": "true",
                    "outSR": "4326",
                    "f": "geojson",
                    "resultOffset": offset,
                    "resultRecordCount": 500,
                },
                timeout=timeout,
            )
            response.raise_for_status()
            payload = response.json()

            if payload.get("error"):
                raise RuntimeError(
                    f"ArcGIS layer {layer_id}: {payload['error']}"
                )

            layer_features = payload.get("features", [])
            for feature in layer_features:
                properties = feature.setdefault("properties", {})
                properties.update({
                    "adamastus_layer": metadata["key"],
                    "adamastus_label": metadata["label"],
                    "adamastus_source": metadata["source"],
                    "adamastus_source_url": metadata["source_url"],
                    "adamastus_colour": metadata["colour"],
                    "adamastus_fill": metadata["fill"],
                })
                features.append(feature)

            offset += len(layer_features)
            if len(layer_features) < 500:
                break

    if not features:
        raise RuntimeError("Os serviços geográficos não devolveram polígonos.")

    return {"type": "FeatureCollection", "features": features}


def fetch_portugal_land(
    session: requests.Session | None = None,
    timeout: int = 45,
) -> dict[str, Any]:
    """Fetch Portugal's land polygons, including the Azores, as GeoJSON."""
    session = session or requests.Session()
    response = session.get(
        PORTUGAL_LAND_LAYER,
        params={
            "where": "COUNTRY='Portugal'",
            "outFields": "COUNTRY",
            "returnGeometry": "true",
            "outSR": "4326",
            "f": "geojson",
        },
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()

    if payload.get("error"):
        raise RuntimeError(
            f"ArcGIS Portugal land layer: {payload['error']}"
        )

    features = payload.get("features", [])
    if not features:
        raise RuntimeError(
            "O serviço geográfico não devolveu a geometria terrestre de Portugal. "
            "Verifique a disponibilidade do serviço World Countries da Esri."
        )

    return {"type": "FeatureCollection", "features": features}


AZORES_EEZ_WFS = "https://geo.vliz.be/geoserver/MarineRegions/wfs"
AZORES_EEZ_MRGID = 8361


def fetch_azores_eez(
    session: requests.Session | None = None,
    timeout: int = 45,
) -> dict[str, Any]:
    """Fetch the Azores EEZ polygon from Marine Regions (EEZ v12).

    The feature is identified by Marine Regions Gazetteer ID 8361. The
    underlying Maritime Boundaries Geodatabase is version 12 (2023).
    """
    session = session or requests.Session()
    response = session.get(
        AZORES_EEZ_WFS,
        params={
            "service": "WFS",
            "version": "1.0.0",
            "request": "GetFeature",
            "typeName": "eez",
            "cql_filter": f"mrgid={AZORES_EEZ_MRGID}",
            "outputformat": "application/json",
        },
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()

    features = payload.get("features", [])
    if not features:
        raise RuntimeError(
            "O serviço Marine Regions não devolveu a geometria da ZEE dos Açores."
        )

    return {"type": "FeatureCollection", "features": features}


def aggregate_event_cells(
    events,
    cell_size: float = 0.25,
    minimum_events: int = 2,
):
    """Aggregate event positions into regular cells and remove singletons."""
    import pandas as pd

    required = {"latitude", "longitude"}
    if not required.issubset(events.columns):
        raise ValueError("Os eventos têm de incluir latitude e longitude.")
    if cell_size <= 0:
        raise ValueError("cell_size tem de ser positivo.")

    data = events.dropna(subset=["latitude", "longitude"]).copy()
    data = data[
        data["latitude"].between(-90, 90)
        & data["longitude"].between(-180, 180)
    ]
    if data.empty:
        return pd.DataFrame(
            columns=["latitude", "longitude", "eventos", "horas_de_pesca"]
        )

    data["latitude_celula"] = (
        (data["latitude"] / cell_size).round() * cell_size
    )
    data["longitude_celula"] = (
        (data["longitude"] / cell_size).round() * cell_size
    )

    aggregations: dict[str, tuple[str, str]] = {
        "eventos": ("event_id", "nunique")
        if "event_id" in data.columns
        else ("latitude", "size")
    }
    if "fishing_hours" in data.columns:
        data["fishing_hours"] = pd.to_numeric(
            data["fishing_hours"], errors="coerce"
        )
        aggregations["horas_de_pesca"] = (
            "fishing_hours", lambda values: values.sum(min_count=1)
        )

    grouped = (
        data.groupby(
            ["latitude_celula", "longitude_celula"], as_index=False
        )
        .agg(**aggregations)
        .rename(columns={
            "latitude_celula": "latitude",
            "longitude_celula": "longitude",
        })
    )
    return grouped[grouped["eventos"] >= minimum_events].reset_index(drop=True)


def filter_cells_by_intensity(cells, minimum_intensity: float = 1.0):
    """Mask cells below the minimum displayed map intensity."""
    if minimum_intensity < 0:
        raise ValueError("minimum_intensity não pode ser negativo.")
    if cells.empty or "intensidade" not in cells.columns:
        return cells.copy()
    import pandas as pd

    intensity = pd.to_numeric(cells["intensidade"], errors="coerce")
    return cells.loc[intensity >= minimum_intensity].copy()


def polygon_rings(feature: dict[str, Any]):
    """Yield polygon exterior rings from a GeoJSON feature."""
    geometry = feature.get("geometry") or {}
    geometry_type = geometry.get("type")
    coordinates = geometry.get("coordinates") or []

    if geometry_type == "Polygon":
        polygons = [coordinates]
    elif geometry_type == "MultiPolygon":
        polygons = coordinates
    else:
        return

    for polygon in polygons:
        if polygon:
            yield polygon[0]


def event_cells_geojson(
    cells,
    cell_size: float = 0.1,
) -> dict[str, Any]:
    """Convert aggregated event cells to vector GeoJSON polygons.

    Vector polygons retain their spatial boundaries when the map is zoomed,
    unlike a rasterised density layer.
    """
    if cell_size <= 0:
        raise ValueError("cell_size tem de ser positivo.")

    features = []
    half_size = cell_size / 2

    for index, row in cells.reset_index(drop=True).iterrows():
        latitude = float(row["latitude"])
        longitude = float(row["longitude"])
        west = longitude - half_size
        east = longitude + half_size
        south = latitude - half_size
        north = latitude + half_size

        features.append({
            "type": "Feature",
            "id": str(index),
            "properties": {
                "eventos": int(row["eventos"]),
                "intensidade": float(row["intensidade"]),
                "latitude": latitude,
                "longitude": longitude,
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [west, south],
                    [east, south],
                    [east, north],
                    [west, north],
                    [west, south],
                ]],
            },
        })

    return {"type": "FeatureCollection", "features": features}
