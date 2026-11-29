"""Collect vessel-level apparent fishing events from Global Fishing Watch."""

from __future__ import annotations

import argparse
import csv
import logging
import os
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import DATABASE_PATH, DATA_DIR
from lotacor.ais.database import (
    finish_collection,
    get_active_fleet_ids,
    initialise_ais_database,
    save_events,
    save_vessels,
    start_collection,
    upsert_fleet_members,
)


LOGGER = logging.getLogger("adamastus.ais")
API_BASE_URL = "https://gateway.api.globalfishingwatch.org/v3"
EVENT_DATASET = "public-global-fishing-events:latest"
VESSEL_DATASET = "public-global-vessel-identity:latest"
FLEET_CSV = DATA_DIR / "azorean_fleet.csv"
PAGE_SIZE = 200


def get_session() -> requests.Session:
    """Create an authenticated HTTP session with conservative retries."""
    token = os.environ.get("GFW_API_ACCESS_TOKEN")
    if not token:
        raise RuntimeError(
            "GFW_API_ACCESS_TOKEN is not set. Add your API token to the environment."
        )

    retry = Retry(
        total=4,
        connect=4,
        read=4,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET", "POST"}),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "Adamastus-AIS-collector/0.1",
    })
    session.mount("https://", adapter)
    return session


def load_fleet_csv(path: Path = FLEET_CSV) -> list[dict[str, Any]]:
    """Read the curated fleet register; only GFW vessel IDs are queried."""
    if not path.exists():
        LOGGER.warning("Fleet register not found: %s", path)
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        headers = set(reader.fieldnames or [])
        required = {"source"}
        identifiers = {"gfw_vessel_id", "mmsi", "imo"}
        if not required.issubset(headers) or not identifiers.intersection(headers):
            raise ValueError(
                "Fleet CSV must contain source and at least one identifier "
                "column: gfw_vessel_id, mmsi or imo."
            )
        return list(reader)


def _request_json(
    session: requests.Session,
    method: str,
    endpoint: str,
    **kwargs: Any,
) -> dict[str, Any]:
    response = session.request(
        method,
        f"{API_BASE_URL}{endpoint}",
        timeout=(15, 120),
        **kwargs,
    )
    if not response.ok:
        detail = response.text[:1000]
        raise RuntimeError(
            f"GFW API request failed ({response.status_code}): {detail}"
        )
    return response.json()


def resolve_azores_eez(session: requests.Session) -> str:
    """Resolve the Azores EEZ identifier from GFW reference data."""
    regions = _request_json(
        session, "GET", "/datasets/public-eez-areas/context-layers"
    )
    matches = [
        region for region in regions
        if "azores" in str(region.get("label", "")).casefold()
    ]
    if len(matches) != 1:
        raise RuntimeError(
            "Could not uniquely resolve the Azores EEZ in GFW reference data. "
            f"Matches: {matches}"
        )
    region_id = str(matches[0]["id"])
    LOGGER.info("Resolved %s (GFW EEZ ID %s)", matches[0]["label"], region_id)
    return region_id


def fetch_events(
    session: requests.Session,
    start_date: str,
    end_date: str,
    region_id: str | None = None,
    vessel_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch every matching event, following the API's nextOffset pagination."""
    if (region_id is None) == (not vessel_ids):
        raise ValueError("Provide exactly one of region_id or vessel_ids.")

    filters: dict[str, Any] = {
        "datasets": [EVENT_DATASET],
        "startDate": start_date,
        "endDate": end_date,
    }
    if region_id is not None:
        filters["region"] = {
            "dataset": "public-eez-areas",
            "id": str(region_id),
        }
    else:
        filters["vessels"] = vessel_ids

    events: list[dict[str, Any]] = []
    offset = 0
    while True:
        payload = _request_json(
            session,
            "POST",
            "/events",
            params={"offset": offset, "limit": PAGE_SIZE},
            json=filters,
        )
        entries = payload.get("entries", [])
        events.extend(entries)
        next_offset = payload.get("nextOffset")
        LOGGER.info(
            "Retrieved %s events (offset %s; total reported %s)",
            len(entries), offset, payload.get("total", "unknown"),
        )
        if next_offset is None or not entries:
            break
        next_offset = int(next_offset)
        if next_offset <= offset:
            raise RuntimeError("GFW API returned a non-advancing nextOffset.")
        offset = next_offset
        time.sleep(0.15)
    return events


def resolve_fleet_members(
    session: requests.Session,
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Resolve MMSI/IMO identifiers to GFW vessel IDs using exact matches."""
    resolved = []
    for record in records:
        vessel_id = str(record.get("gfw_vessel_id", "")).strip()
        if vessel_id:
            resolved.append(record)
            continue

        identifier_type = None
        identifier = None
        for key in ("imo", "mmsi"):
            value = str(record.get(key, "")).strip()
            if value:
                identifier_type = key
                identifier = value
                break
        if not identifier or not record.get("source", "").strip():
            LOGGER.warning("Skipping fleet row without a usable identifier/source: %s", record)
            continue

        payload = _request_json(
            session,
            "GET",
            "/vessels/search",
            params={
                "query": identifier,
                "datasets[0]": VESSEL_DATASET,
                "limit": 50,
            },
        )
        matches = set()
        for entry in payload.get("entries", []):
            identities = entry.get("selfReportedInfo") or []
            if isinstance(identities, dict):
                identities = [identities]
            for identity in identities:
                identity_key = "ssvid" if identifier_type == "mmsi" else "imo"
                candidate = str(identity.get(identity_key, "")).strip()
                if candidate == identifier and identity.get("id"):
                    matches.add(str(identity["id"]))

        if len(matches) == 1:
            record["gfw_vessel_id"] = matches.pop()
            resolved.append(record)
            LOGGER.info("Resolved %s %s to a GFW vessel ID", identifier_type, identifier)
        elif not matches:
            LOGGER.warning("No exact GFW match for %s %s", identifier_type, identifier)
        else:
            LOGGER.warning(
                "Ambiguous GFW match for %s %s (%s vessel IDs); not assigning",
                identifier_type, identifier, len(matches),
            )
        time.sleep(0.1)

    return resolved


def collect_events(
    session: requests.Session,
    cohort: str,
    start_date: str,
    end_date: str,
    region_id: str | None = None,
    vessel_ids: list[str] | None = None,
) -> tuple[int, int]:
    """Retrieve fishing events for one monitoring cohort and persist them."""
    log_id = start_collection(cohort, start_date, end_date, EVENT_DATASET)
    try:
        events = fetch_events(
            session, start_date, end_date,
            region_id=region_id, vessel_ids=vessel_ids,
        )
        event_count, vessel_count = save_events(
            events,
            cohort=cohort,
            dataset=EVENT_DATASET,
            region_id=region_id if cohort == "azores_eez" else None,
        )
        finish_collection(log_id, "success", event_count, vessel_count)
        LOGGER.info(
            "%s: stored %s events involving %s vessels",
            cohort, event_count, vessel_count,
        )
        return event_count, vessel_count
    except Exception as exc:
        finish_collection(log_id, "failed", error=str(exc))
        raise


def _first_value(record: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = record.get(key)
        if value not in (None, ""):
            return value
    return None


def refresh_vessel_identities(session: requests.Session) -> int:
    """Refresh GFW identity records for vessels already observed."""
    with sqlite3.connect(DATABASE_PATH) as connection:
        rows = connection.execute(
            """SELECT DISTINCT gfw_vessel_id
               FROM ais_fishing_events
               WHERE gfw_vessel_id IS NOT NULL"""
        ).fetchall()
    vessel_ids = [row[0] for row in rows]
    saved = 0

    for offset in range(0, len(vessel_ids), 50):
        batch = vessel_ids[offset:offset + 50]
        params = {"datasets[0]": VESSEL_DATASET}
        params.update({f"ids[{index}]": value
                       for index, value in enumerate(batch)})
        payload = _request_json(session, "GET", "/vessels", params=params)
        saved += save_vessels(payload.get("entries", []))
        time.sleep(0.1)

    return saved


def run_collection(
    start_date: str,
    end_date: str,
    cohort: str = "both",
    fleet_csv: Path = FLEET_CSV,
) -> None:
    session = get_session()
    initialise_ais_database()

    if cohort in {"both", "azorean_fleet"}:
        members = load_fleet_csv(fleet_csv)
        members = resolve_fleet_members(session, members)
        count = upsert_fleet_members(members)
        LOGGER.info("Loaded %s fleet membership records", count)

    if cohort in {"both", "azores_eez"}:
        region_id = resolve_azores_eez(session)
        collect_events(
            session, "azores_eez", start_date, end_date, region_id=region_id
        )

    if cohort in {"both", "azorean_fleet"}:
        fleet_ids = get_active_fleet_ids()
        if fleet_ids:
            collect_events(
                session, "azorean_fleet", start_date, end_date,
                vessel_ids=fleet_ids,
            )
        else:
            LOGGER.warning(
                "No active Azorean fleet GFW vessel IDs. "
                "Populate data/azorean_fleet.csv before fleet-wide collection."
            )

    identity_count = refresh_vessel_identities(session)
    LOGGER.info("Updated identity records for %s vessels", identity_count)


def parse_arguments() -> argparse.Namespace:
    latest_end = date.today() - timedelta(days=5)
    default_start = latest_end - timedelta(days=14)

    parser = argparse.ArgumentParser(
        description="Collect AIS-derived fishing events for Adamastus."
    )
    parser.add_argument("--start-date", default=default_start.isoformat())
    parser.add_argument(
        "--end-date", default=latest_end.isoformat(),
        help="Exclusive end date (YYYY-MM-DD); defaults to five days ago.",
    )
    parser.add_argument(
        "--cohort", choices=["both", "azores_eez", "azorean_fleet"],
        default="azores_eez",
    )
    parser.add_argument("--fleet-csv", type=Path, default=FLEET_CSV)
    parser.add_argument("--init-db", action="store_true")
    parser.add_argument("--log-level", default="INFO")
    return parser.parse_args()


def main() -> int:
    args = parse_arguments()
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    initialise_ais_database()
    if args.init_db:
        LOGGER.info("AIS tables initialised in %s", DATABASE_PATH)
        return 0

    start = date.fromisoformat(args.start_date)
    end = date.fromisoformat(args.end_date)
    if start >= end:
        raise ValueError("--start-date must be earlier than --end-date.")

    try:
        run_collection(
            args.start_date, args.end_date, args.cohort, args.fleet_csv
        )
    except Exception:
        LOGGER.exception("AIS collection failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
