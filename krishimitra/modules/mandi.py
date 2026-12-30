from __future__ import annotations

from typing import Any


def latest_price(observations: list[dict[str, Any]]) -> float:
    if not observations:
        raise ValueError("At least one price observation is required.")
    latest = max(observations, key=lambda row: str(row["date"]))
    return float(latest["modal_price_inr_per_quintal"])
