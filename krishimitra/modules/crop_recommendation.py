from __future__ import annotations

from typing import Any

from krishimitra.modules.units import convert_weight


def recommend_crops(
    crops: list[dict[str, Any]],
    *,
    soil: str,
    season: str,
    water_mm: int,
) -> list[dict[str, Any]]:
    """Rank sample crops by transparent soil, season and water fit."""
    ranked = []
    for crop in crops:
        reasons = []
        score = 0
        soils = [item.strip().lower() for item in str(crop.get("soil_types", "")).split(",")]
        if soil.strip().lower() in soils:
            score += 1
            reasons.append("soil fit")
        if str(crop.get("season", "")).strip().lower() == season.strip().lower():
            score += 1
            reasons.append("season fit")
        water_need = float(crop.get("water_need_mm", 0))
        if water_mm >= water_need:
            score += 1
            reasons.append("water budget meets sample need")
        else:
            reasons.append("water budget below sample need")
        ranked.append({**crop, "score": score, "reasons": reasons})
    return sorted(ranked, key=lambda row: (-row["score"], str(row.get("crop", ""))))


def estimate_profit(
    crop: dict[str, Any],
    *,
    area_ha: float,
    yield_factor: float = 1.0,
    price_per_quintal: float | None = None,
) -> dict[str, float]:
    """Compute illustrative revenue and gross margin using catalog assumptions."""
    if area_ha <= 0:
        raise ValueError("Area must be greater than zero.")
    if yield_factor < 0:
        raise ValueError("Yield factor cannot be negative.")
    yield_metric_tonnes_per_ha = float(crop["expected_yield_metric_tonnes_per_hectare"])
    price = float(
        price_per_quintal
        if price_per_quintal is not None
        else crop["price_inr_per_quintal"]
    )
    cost = float(crop["cost_per_ha"]) * area_ha
    production_metric_tonnes = yield_metric_tonnes_per_ha * yield_factor * area_ha
    production_quintals = convert_weight(
        production_metric_tonnes,
        "Metric Tonne",
        "Quintal",
    )
    revenue = production_quintals * price
    return {
        "revenue": revenue,
        "cost": cost,
        "gross_margin": revenue - cost,
        "production_metric_tonnes": production_metric_tonnes,
        "production_quintals": production_quintals,
    }
