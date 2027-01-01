from __future__ import annotations

from math import isfinite
from typing import Any, TypedDict


SOIL_PROFILE_PROVENANCE = "User-entered field or soil-test data; not independently verified."
AGRONOMY_SAMPLE_PROVENANCE = "Synthetic demonstration assumption; not verified agronomic guidance."
SOIL_GROUPS = (
    "Deep Black Soil",
    "Medium Black Soil",
    "Shallow Black Soil",
    "Alluvial Soil",
    "Red and Yellow Soil",
    "Mixed Red and Black Soil",
    "Red and Lateritic Soil",
    "Other / Unknown",
)
SOIL_TEXTURES = (
    "Loamy",
    "Clayey",
    "Sandy",
    "Silty",
    "Clay Loam",
    "Sandy Loam",
    "Other / Unknown",
)
SOIL_DATA_SOURCES = (
    "Soil Health Card",
    "Laboratory Test",
    "Farmer Entered",
    "District Baseline",
    "Unknown",
)


class DistrictSoilProfile(TypedDict):
    district: str
    soil_type: str
    soil_ph: float | None
    soil_moisture_pct: float | None
    source_notes: str
    provenance: str


class FarmSoilProfile(TypedDict):
    profile_id: str
    district: str
    village: str
    soil_group: str
    soil_texture: str
    soil_depth_cm: float | None
    soil_ph: float | None
    soil_moisture_pct: float | None
    organic_carbon_pct: float | None
    nitrogen_status: str | None
    phosphorus_status: str | None
    potassium_status: str | None
    electrical_conductivity_ds_m: float | None
    soil_test_date: str | None
    data_source: str
    measurement_notes: str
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


def save_farm_soil_profile(
    profiles: dict[str, FarmSoilProfile],
    *,
    profile_id: str,
    district: str,
    village: str = "",
    soil_group: str,
    soil_texture: str,
    soil_depth_cm: float | None = None,
    soil_ph: float | None = None,
    soil_moisture_pct: float | None = None,
    organic_carbon_pct: float | None = None,
    nitrogen_status: str | None = None,
    phosphorus_status: str | None = None,
    potassium_status: str | None = None,
    electrical_conductivity_ds_m: float | None = None,
    soil_test_date: str | None = None,
    data_source: str = "Unknown",
    measurement_notes: str = "",
) -> dict[str, FarmSoilProfile]:
    """Validate and store distinct soil group, texture, and provenance fields."""
    from datetime import date
    from uuid import uuid4

    district_name = district.strip()
    if not district_name:
        raise ValueError("Select a district for the farm soil profile.")
    if soil_group not in SOIL_GROUPS:
        raise ValueError("Select a supported soil group.")
    if soil_texture not in SOIL_TEXTURES:
        raise ValueError("Select a supported soil texture.")
    if data_source not in SOIL_DATA_SOURCES:
        raise ValueError("Select a supported soil data source.")

    optional_values = {
        "soil depth": (soil_depth_cm, 0, None),
        "soil pH": (soil_ph, 0, 14),
        "soil moisture": (soil_moisture_pct, 0, 100),
        "organic carbon": (organic_carbon_pct, 0, 100),
        "electrical conductivity": (electrical_conductivity_ds_m, 0, None),
    }
    normalized: dict[str, float | None] = {}
    for label, (value, minimum, maximum) in optional_values.items():
        if value is None:
            normalized[label] = None
            continue
        number = float(value)
        if not isfinite(number) or number < minimum or (maximum is not None and number > maximum):
            limit = f"between {minimum:g} and {maximum:g}" if maximum is not None else f"at least {minimum:g}"
            raise ValueError(f"{label.title()} must be finite and {limit}.")
        normalized[label] = number
    if soil_test_date:
        try:
            date.fromisoformat(soil_test_date)
        except ValueError as error:
            raise ValueError("Soil test date must use YYYY-MM-DD format.") from error

    key = profile_id.strip() or str(uuid4())
    updated = dict(profiles)
    updated[key] = {
        "profile_id": key,
        "district": district_name,
        "village": village.strip(),
        "soil_group": soil_group,
        "soil_texture": soil_texture,
        "soil_depth_cm": normalized["soil depth"],
        "soil_ph": normalized["soil pH"],
        "soil_moisture_pct": normalized["soil moisture"],
        "organic_carbon_pct": normalized["organic carbon"],
        "nitrogen_status": nitrogen_status.strip() if nitrogen_status else None,
        "phosphorus_status": phosphorus_status.strip() if phosphorus_status else None,
        "potassium_status": potassium_status.strip() if potassium_status else None,
        "electrical_conductivity_ds_m": normalized["electrical conductivity"],
        "soil_test_date": soil_test_date,
        "data_source": data_source,
        "measurement_notes": measurement_notes.strip(),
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
