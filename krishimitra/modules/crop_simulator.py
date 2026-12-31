"""Transparent crop economics helpers for the farm-plan simulator.

All values are intended for scenario planning. The supplied CSVs are synthetic
starter data and must not be treated as a prescription or a price forecast.
"""

from __future__ import annotations

from math import isfinite
from pathlib import Path
from typing import Any

import pandas as pd


SCENARIO_FACTORS = {"Worst": 0.70, "Average": 1.00, "Best": 1.20}
DEFAULT_SOIL_PATH = Path(__file__).resolve().parents[2] / "data" / "sample" / "mp_district_soil.csv"


def load_district_soil(path: Path = DEFAULT_SOIL_PATH) -> pd.DataFrame:
    """Load the synthetic district baseline table without mutating source data."""
    return pd.read_csv(path)


def _number(crop: dict[str, Any], key: str, default: float = 0.0) -> float:
    value = float(crop.get(key, default))
    if not isfinite(value) or value < 0:
        raise ValueError(f"{key} must be finite and non-negative.")
    return value


def predicted_yield(
    crop: dict[str, Any],
    *,
    area_ha: float,
    water_available_mm: float,
    soil_fit: bool = True,
    weather_fit: bool = True,
) -> dict[str, float]:
    """Estimate yield from catalog yield and transparent suitability factors."""
    area = _number({"area": area_ha}, "area")
    water = _number({"water": water_available_mm}, "water")
    expected = _number(crop, "expected_yield_metric_tonnes_per_hectare")
    water_need = _number(crop, "water_need_mm")
    water_factor = 1.0 if water_need == 0 else min(1.0, water / water_need)
    soil_factor = 1.0 if soil_fit else 0.85
    weather_factor = 1.0 if weather_fit else 0.80
    factor = max(0.0, min(1.0, water_factor * soil_factor * weather_factor))
    return {
        "yield_factor": factor,
        "yield_metric_tonnes_per_ha": expected * factor,
        "production_metric_tonnes": expected * factor * area,
        "water_factor": water_factor,
    }


def calculate_scenario(
    crop: dict[str, Any],
    *,
    area_ha: float,
    price_per_quintal: float,
    scenario: str = "Average",
    water_available_mm: float | None = None,
) -> dict[str, Any]:
    """Calculate revenue, itemized costs and margin for one yield scenario."""
    if scenario not in SCENARIO_FACTORS:
        raise ValueError(f"Unknown scenario: {scenario}")
    area = _number({"area": area_ha}, "area")
    price = _number({"price": price_per_quintal}, "price")
    base_yield = _number(crop, "expected_yield_metric_tonnes_per_hectare")
    yield_factor = SCENARIO_FACTORS[scenario]
    if water_available_mm is not None:
        suitability = predicted_yield(
            crop, area_ha=area, water_available_mm=water_available_mm
        )
        yield_factor *= suitability["yield_factor"]
    production_tonnes = base_yield * yield_factor * area
    production_quintals = production_tonnes * 10
    costs = {
        "Seed": _number(crop, "seed_cost_inr_per_ha") * area,
        "Fertilizer": _number(crop, "fertilizer_cost_inr_per_ha") * area,
        "Pesticide": _number(crop, "pesticide_cost_inr_per_ha") * area,
        "Labour": _number(crop, "labour_cost_inr_per_ha") * area,
        "Irrigation": _number(crop, "irrigation_cost_inr_per_ha") * area,
    }
    catalog_cost = _number(crop, "cost_per_ha") * area
    # Preserve the existing all-in assumption while making the new cost rows visible.
    listed_cost = sum(costs.values())
    costs["Other cultivation costs"] = max(0.0, catalog_cost - listed_cost)
    total_cost = sum(costs.values())
    revenue = production_quintals * price
    return {
        "scenario": scenario,
        "yield_factor": yield_factor,
        "production_metric_tonnes": production_tonnes,
        "production_quintals": production_quintals,
        "revenue": revenue,
        "cost": total_cost,
        "gross_margin": revenue - total_cost,
        "costs": costs,
    }


def compare_scenarios(
    crop: dict[str, Any],
    *,
    area_ha: float,
    price_per_quintal: float,
    water_available_mm: float | None = None,
) -> list[dict[str, Any]]:
    """Return worst/average/best results in display order."""
    return [
        calculate_scenario(
            crop,
            area_ha=area_ha,
            price_per_quintal=price_per_quintal,
            scenario=scenario,
            water_available_mm=water_available_mm,
        )
        for scenario in ("Worst", "Average", "Best")
    ]


def record_yield_tracking(
    rows: list[dict[str, Any]], *, crop: str, season: str, area_ha: float,
    estimated_yield_quintals: float, actual_yield_quintals: float,
) -> list[dict[str, Any]]:
    """Append one estimated-vs-actual record with basic validation."""
    values = [area_ha, estimated_yield_quintals, actual_yield_quintals]
    if not crop.strip() or not season.strip() or any(not isfinite(float(value)) or float(value) < 0 for value in values):
        raise ValueError("Crop, season and non-negative numeric tracking values are required.")
    return [*rows, {"crop": crop.strip(), "season": season.strip(), "area_ha": float(area_ha),
                    "estimated_yield_quintals": float(estimated_yield_quintals),
                    "actual_yield_quintals": float(actual_yield_quintals)}]
