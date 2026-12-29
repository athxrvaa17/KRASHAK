from __future__ import annotations

from math import isfinite
from typing import Any, TypedDict


SOIL_PROFILE_PROVENANCE = "User-entered field or soil-test data; not independently verified."
AGRONOMY_SAMPLE_PROVENANCE = "Synthetic demonstration assumption; not verified agronomic guidance."


class DistrictSoilProfile(TypedDict):
    district: str
    soil_type: str
    soil_ph: float | None
    soil_moisture_pct: float | None
    source_notes: str
    provenance: str


def save_district_soil_profile(
    profiles: dict[str, DistrictSoilProfile],
    *,
    district: str,
    soil_type: str,
    soil_ph: float | None,
    soil_moisture_pct: float | None,
    source_notes: str,
) -> dict[str, DistrictSoilProfile]:
    """Save user-entered soil observations by district for this session."""
    district_name = district.strip()
    if not district_name:
        raise ValueError("Enter a district name for the soil profile.")
    if not soil_type.strip():
        raise ValueError("Select a soil type for the soil profile.")
    notes = source_notes.strip()
    if not notes:
        raise ValueError("Add the soil test source or measurement notes.")
    if soil_ph is not None and (
        not isfinite(float(soil_ph)) or not 0 <= float(soil_ph) <= 14
    ):
        raise ValueError("Soil pH must be between 0 and 14.")
    if soil_moisture_pct is not None and (
        not isfinite(float(soil_moisture_pct))
        or not 0 <= float(soil_moisture_pct) <= 100
    ):
        raise ValueError("Soil moisture must be between 0 and 100 percent.")
    updated = dict(profiles)
    updated[district_name] = {
        "district": district_name,
        "soil_type": soil_type.strip(),
        "soil_ph": None if soil_ph is None else float(soil_ph),
        "soil_moisture_pct": (
            None if soil_moisture_pct is None else float(soil_moisture_pct)
        ),
        "source_notes": notes,
        "provenance": SOIL_PROFILE_PROVENANCE,
    }
    return updated


def nutrient_requirements(crop: dict[str, Any], area_hectares: float) -> dict[str, float]:
    """Scale illustrative elemental/fertilizer nutrient references by area."""
    area = float(area_hectares)
    if not isfinite(area) or area < 0:
        raise ValueError("Area must be a finite, non-negative number.")
    per_hectare = {
        "N": float(crop["nitrogen_kg_per_ha"]),
        "P2O5": float(crop["phosphate_kg_per_ha"]),
        "K2O": float(crop["potash_kg_per_ha"]),
    }
    if any(not isfinite(value) or value < 0 for value in per_hectare.values()):
        raise ValueError("NPK reference rates must be finite, non-negative numbers.")
    return {
        **{f"{nutrient}_kg_per_ha": rate for nutrient, rate in per_hectare.items()},
        **{f"{nutrient}_kg_total": rate * area for nutrient, rate in per_hectare.items()},
    }


def input_cost_breakdown(crop: dict[str, Any], area_hectares: float) -> dict[str, Any]:
    """Break the illustrative all-in crop cost into listed inputs and remaining costs."""
    area = float(area_hectares)
    if not isfinite(area) or area < 0:
        raise ValueError("Area must be a finite, non-negative number.")
    total_cost = float(crop["cost_per_ha"]) * area
    inputs = {
        label: float(crop[column]) * area
        for label, column in (
            ("Seed", "seed_cost_inr_per_ha"),
            ("Fertilizer", "fertilizer_cost_inr_per_ha"),
            ("Pesticide", "pesticide_cost_inr_per_ha"),
        )
    }
    if not isfinite(total_cost) or total_cost < 0:
        raise ValueError("Catalog cultivation cost must be finite and non-negative.")
    if any(not isfinite(value) or value < 0 for value in inputs.values()):
        raise ValueError("Input cost estimates must be finite and non-negative.")
    other_cost = total_cost - sum(inputs.values())
    if other_cost < 0:
        raise ValueError("Listed input costs exceed the crop's all-in cost assumption.")
    return {
        "inputs": inputs,
        "other_cost": other_cost,
        "total_cost": total_cost,
    }
