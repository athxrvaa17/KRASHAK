from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CALENDAR_PATH = PROJECT_ROOT / "data" / "agronomy" / "crop_calendar.json"


def load_crop_calendar(path: Path = DEFAULT_CALENDAR_PATH) -> list[dict[str, Any]]:
    """Load calendar entries and validate IDs, seasons, and date ordering."""
    try:
        with path.open(encoding="utf-8") as file:
            catalog = json.load(file)
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not load crop calendar: {error}") from error
    records = catalog.get("records") if isinstance(catalog, dict) else None
    if not isinstance(records, list):
        raise ValueError("Crop calendar must contain a records list.")
    seen_crop_seasons: set[tuple[str, str]] = set()
    for record in records:
        if not isinstance(record, dict) or not all(
            isinstance(record.get(field), str) and record[field].strip()
            for field in ("crop_id", "season")
        ):
            raise ValueError("Every crop calendar record needs a crop ID and season.")
        if record["season"] not in {"Kharif", "Rabi", "Zaid"}:
            raise ValueError(f"Unsupported crop calendar season: {record['season']}.")
        key = (record["crop_id"].casefold(), record["season"].casefold())
        if key in seen_crop_seasons:
            raise ValueError(f"Duplicate calendar entry for {record['crop_id']} in {record['season']}.")
        seen_crop_seasons.add(key)
        date_fields = [
            record.get(field)
            for field in ("sowing_start", "sowing_end", "harvest_start", "harvest_end")
        ]
        if any(value is not None and not isinstance(value, str) for value in date_fields):
            raise ValueError(f"Calendar dates for {record['crop_id']} must be strings or null.")
        parsed_dates = []
        for value in date_fields:
            if value is None:
                parsed_dates.append(None)
                continue
            try:
                parsed_dates.append(date.fromisoformat(value))
            except ValueError as error:
                raise ValueError(
                    f"Calendar dates for {record['crop_id']} must use YYYY-MM-DD format."
                ) from error
        for start_index, end_index, label in ((0, 1, "sowing"), (2, 3, "harvest")):
            start, end = parsed_dates[start_index], parsed_dates[end_index]
            if start is not None and end is not None and start > end:
                raise ValueError(f"{label.title()} end date precedes start for {record['crop_id']}.")
    return records


def get_crop_calendar_entries(
    records: list[dict[str, Any]],
    *,
    season: str,
    district_id: str | None = None,
    agro_climatic_zone_id: str | None = None,
) -> list[dict[str, Any]]:
    """Filter calendar records while retaining explicit pending-data entries."""
    selected_season = season.strip().casefold()
    if selected_season not in {"kharif", "rabi", "zaid"}:
        raise ValueError("Select Kharif, Rabi, or Zaid for the crop calendar.")
    result = []
    for record in records:
        if str(record.get("season", "")).casefold() != selected_season:
            continue
        configured_districts = record.get("district_ids")
        configured_zones = record.get("agro_climatic_zone_ids")
        if configured_districts is not None and district_id is not None:
            if district_id not in configured_districts:
                continue
        if configured_zones is not None and agro_climatic_zone_id is not None:
            if agro_climatic_zone_id not in configured_zones:
                continue
        status = record.get("verification_status", "DATA_PENDING")
        label = {
            "VERIFIED": "Indicative window",
            "PARTIALLY_VERIFIED": "Partially verified; confirm locally",
            "NOT_VERIFIED": "Not verified",
            "OUTDATED": "Historical source; review needed",
            "DATA_PENDING": "Dates pending verification",
        }.get(status, "Dates pending verification")
        result.append(
            {
                **record,
                "calendar_label": label,
            }
        )
    return result
