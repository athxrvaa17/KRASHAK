from __future__ import annotations

from datetime import date, datetime, timedelta
from statistics import mean
from typing import Any


def latest_price(observations: list[dict[str, Any]]) -> float:
    if not observations:
        raise ValueError("At least one price observation is required.")
    latest = max(observations, key=lambda row: str(row["date"]))
    return float(latest["modal_price_inr_per_quintal"])


def build_demo_forecast(
    observations: list[dict[str, Any]],
    *,
    days: int = 7,
) -> list[dict[str, Any]]:
    """Repeat the recent mean as a deliberately simple, labeled baseline."""
    if days < 1 or days > 90:
        raise ValueError("Forecast horizon must be between 1 and 90 days.")
    if not observations:
        return []
    ordered = sorted(observations, key=lambda row: str(row["date"]))
    recent = ordered[-min(7, len(ordered)):]
    baseline = mean(float(row["modal_price_inr_per_quintal"]) for row in recent)
    last_day = datetime.fromisoformat(str(ordered[-1]["date"])).date()
    return [
        {"date": (last_day + timedelta(days=offset)).isoformat(),
         "baseline_price_inr_per_quintal": round(baseline, 2),
         "method": "recent 7-observation mean"}
        for offset in range(1, days + 1)
    ]
