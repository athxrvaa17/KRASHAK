from __future__ import annotations

from typing import Any


def search_storage(
    facilities: list[dict[str, Any]],
    *,
    district: str = "All",
    crop: str = "Any",
    max_rate: float | None = None,
) -> list[dict[str, Any]]:
    results = []
    for facility in facilities:
        supported = [item.strip().lower() for item in str(facility.get("crops", "")).split(",")]
        if district != "All" and str(facility.get("district", "")).lower() != district.lower():
            continue
        if crop != "Any" and crop.lower() not in supported:
            continue
        if max_rate is not None and float(facility.get("rate_inr_per_quintal_month", 0)) > max_rate:
            continue
        results.append(facility)
    return results
