from __future__ import annotations

from math import isfinite
from typing import Any

from krishimitra.modules.units import convert_weight


def _crop_seasons(crop: dict[str, Any]) -> list[str]:
    raw_seasons = crop.get("seasons", crop.get("season", ""))
    if isinstance(raw_seasons, (list, tuple, set)):
        values = raw_seasons
    else:
        values = str(raw_seasons).replace("|", ",").split(",")
    return [str(value).strip().lower() for value in values if str(value).strip()]


def _within_range(value: float, crop: dict[str, Any], minimum: str, maximum: str) -> bool:
    low, high = float(crop[minimum]), float(crop[maximum])
    if not isfinite(low) or not isfinite(high) or low > high:
        raise ValueError(f"Invalid crop profile range: {minimum}/{maximum}.")
    return low <= value <= high


def recommend_crops(
    crops: list[dict[str, Any]],
    *,
    soil: str,
    season: str,
    water_mm: float,
    soil_ph: float | None = None,
    soil_moisture_pct: float | None = None,
    rainfall_mm: float = 0,
    weather_temperature_c: float | None = None,
) -> list[dict[str, Any]]:
    """Rank crops using transparent catalog ranges and user-entered conditions."""
    irrigation_water = float(water_mm)
    forecast_rainfall = float(rainfall_mm)
    if (
        not isfinite(irrigation_water)
        or irrigation_water < 0
        or not isfinite(forecast_rainfall)
        or forecast_rainfall < 0
    ):
        raise ValueError("Available water and rainfall must be finite and non-negative.")
    available_water = irrigation_water + forecast_rainfall
    optional_measurements = {
        "soil pH": soil_ph,
        "soil moisture": soil_moisture_pct,
        "weather temperature": weather_temperature_c,
    }
    for label, measurement in optional_measurements.items():
        if measurement is not None and not isfinite(float(measurement)):
            raise ValueError(f"{label.title()} must be finite.")
    if soil_ph is not None and not 0 <= float(soil_ph) <= 14:
        raise ValueError("Soil pH must be between 0 and 14.")
    if soil_moisture_pct is not None and not 0 <= float(soil_moisture_pct) <= 100:
        raise ValueError("Soil moisture must be between 0 and 100 percent.")

    ranked = []
    for crop in crops:
        reasons = []
        score = 0
        criteria_count = 3
        soils = [item.strip().lower() for item in str(crop.get("soil_types", "")).split(",")]
        if soil.strip().lower() in soils:
            score += 1
            reasons.append("soil fit")
        if season.strip().lower() in _crop_seasons(crop):
            score += 1
            reasons.append("season fit")
        water_need = float(crop.get("water_need_mm", 0))
        if not isfinite(water_need) or water_need < 0:
            raise ValueError("Crop water need must be finite and non-negative.")
        water_suitability_pct = 100.0 if water_need == 0 else min(
            100.0, available_water / water_need * 100.0
        )
        if available_water >= water_need:
            score += 1
            reasons.append("available water meets sample profile")
        else:
            reasons.append("available water below sample profile")
        if forecast_rainfall:
            reasons.append(f"includes {forecast_rainfall:g} mm user-entered forecast rain")

        measured_ranges = (
            (
                soil_ph,
                "soil_ph_min",
                "soil_ph_max",
                "soil pH fits sample range",
                "soil pH outside sample range",
            ),
            (
                soil_moisture_pct,
                "soil_moisture_min_pct",
                "soil_moisture_max_pct",
                "soil moisture fits sample range",
                "soil moisture outside sample range",
            ),
            (
                weather_temperature_c,
                "temperature_min_c",
                "temperature_max_c",
                "user-entered temperature fits sample range",
                "user-entered temperature outside sample range",
            ),
        )
        for measurement, minimum, maximum, fit_reason, mismatch_reason in measured_ranges:
            if measurement is None:
                continue
            criteria_count += 1
            if _within_range(float(measurement), crop, minimum, maximum):
                score += 1
                reasons.append(fit_reason)
            else:
                reasons.append(mismatch_reason)

        ranked.append(
            {
                **crop,
                "score": score,
                "criteria_count": criteria_count,
                "available_water_mm": available_water,
                "water_suitability_pct": water_suitability_pct,
                "reasons": reasons,
            }
        )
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
