from __future__ import annotations

import json
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DISTRICT_PATH = PROJECT_ROOT / "data" / "agronomy" / "mp_districts.json"
DEFAULT_ZONE_PATH = PROJECT_ROOT / "data" / "agronomy" / "agro_climatic_zones.json"
VERIFICATION_STATUSES = {
    "VERIFIED",
    "PARTIALLY_VERIFIED",
    "NOT_VERIFIED",
    "DATA_PENDING",
    "OUTDATED",
}


def _load_json(path: Path) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8") as file:
            value = json.load(file)
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not load agronomy catalog {path.name}: {error}") from error
    if not isinstance(value, dict):
        raise ValueError(f"Agronomy catalog {path.name} must contain a JSON object.")
    return value


def load_mp_district_catalog(
    district_path: Path = DEFAULT_DISTRICT_PATH,
    zone_path: Path = DEFAULT_ZONE_PATH,
) -> dict[str, Any]:
    """Load MP districts and zones, rejecting broken IDs and statuses."""
    districts = _load_json(district_path)
    zones = _load_json(zone_path)
    zone_ids = {
        item.get("zone_id")
        for item in zones.get("zones", [])
        if isinstance(item, dict) and isinstance(item.get("zone_id"), str)
    }
    district_rows = districts.get("districts")
    if not isinstance(district_rows, list) or not district_rows:
        raise ValueError("District catalog must contain a non-empty districts list.")

    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for item in district_rows:
        if not isinstance(item, dict):
            raise ValueError("Every district catalog entry must be an object.")
        district_id = item.get("district_id")
        district_name = item.get("district_name")
        status = item.get("verification_status")
        zone_id = item.get("agro_climatic_zone_id")
        if not isinstance(district_id, str) or not district_id.strip():
            raise ValueError("Every district needs a non-empty district_id.")
        if not isinstance(district_name, str) or not district_name.strip():
            raise ValueError("Every district needs a non-empty district_name.")
        if district_id.casefold() in seen_ids or district_name.casefold() in seen_names:
            raise ValueError("District IDs and names must be unique, ignoring case.")
        if status not in VERIFICATION_STATUSES:
            raise ValueError(f"Unsupported district verification status: {status!r}.")
        if zone_id is not None and zone_id not in zone_ids:
            raise ValueError(f"District {district_name} references an unknown agro-climatic zone.")
        seen_ids.add(district_id.casefold())
        seen_names.add(district_name.casefold())
    return {"district_catalog": districts, "zone_catalog": zones}


def find_mp_district(name: str, catalog: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Find a district by canonical name or an explicitly configured alias."""
    query = name.strip().casefold()
    if not query:
        return None
    active_catalog = catalog or load_mp_district_catalog()
    for district in active_catalog["district_catalog"]["districts"]:
        names = [district["district_name"], *district.get("aliases", [])]
        if any(query == value.casefold() for value in names):
            return dict(district)
    return None

