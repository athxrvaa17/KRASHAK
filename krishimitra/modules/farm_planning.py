from __future__ import annotations

import json
from datetime import date, datetime, timezone
from math import isfinite
from pathlib import Path
from typing import Any
from uuid import uuid4

from krishimitra.modules.agronomy import SOIL_DATA_SOURCES, SOIL_GROUPS, SOIL_TEXTURES
from krishimitra.modules.units import AREA_UNITS, HECTARES_PER_ACRE


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CROP_CATALOG_PATH = PROJECT_ROOT / "data" / "agronomy" / "crop_catalog.json"
DEFAULT_RECOMMENDATION_WEIGHTS_PATH = (
    PROJECT_ROOT / "data" / "agronomy" / "recommendation_weights.json"
)
IRRIGATION_TYPES = (
    "Rainfed",
    "Borewell",
    "Open Well",
    "Canal",
    "Mixed Irrigation",
    "Other",
)


def load_farm_planning_data(
    crop_catalog_path: Path = DEFAULT_CROP_CATALOG_PATH,
    weights_path: Path = DEFAULT_RECOMMENDATION_WEIGHTS_PATH,
) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """Load crop and weight data without treating pending data as verified."""
    try:
        with crop_catalog_path.open(encoding="utf-8") as file:
            crop_catalog = json.load(file)
        with weights_path.open(encoding="utf-8") as file:
            weight_config = json.load(file)
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not load Farm Plan data: {error}") from error
    crops = crop_catalog.get("crops") if isinstance(crop_catalog, dict) else None
    weights = weight_config.get("weights") if isinstance(weight_config, dict) else None
    if not isinstance(crops, list) or not crops:
        raise ValueError("Farm Plan crop catalog must contain a non-empty crops list.")
    if not isinstance(weights, dict):
        raise ValueError("Farm Plan recommendation weights must be a JSON object.")
    ids = [crop.get("crop_id") for crop in crops if isinstance(crop, dict)]
    if len(ids) != len(crops) or any(not isinstance(item, str) or not item for item in ids):
        raise ValueError("Every Farm Plan crop record needs a non-empty crop_id.")
    if len({item.casefold() for item in ids}) != len(ids):
        raise ValueError("Farm Plan crop IDs must be unique, ignoring case.")
    if any(not isinstance(value, (int, float)) or isinstance(value, bool) for value in weights.values()):
        raise ValueError("Farm Plan weights must be numeric values.")
    return crops, {str(key): float(value) for key, value in weights.items()}


def save_farm_profile(
    profiles: dict[str, dict[str, Any]],
    *,
    profile: dict[str, Any],
    profile_id: str | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, dict[str, Any]], str]:
    """Validate and save one session-scoped farm profile, preserving create time."""
    required_text = ("district", "soil_group", "soil_texture", "data_source")
    normalized_profile = dict(profile)
    for field in required_text:
        value = normalized_profile.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field.replace('_', ' ').title()} is required.")
        normalized_profile[field] = value.strip()
    if normalized_profile["soil_group"] not in SOIL_GROUPS:
        raise ValueError("Select a supported soil group.")
    if normalized_profile["soil_texture"] not in SOIL_TEXTURES:
        raise ValueError("Select a supported soil texture.")
    if normalized_profile["data_source"] not in SOIL_DATA_SOURCES:
        raise ValueError("Select a supported soil data source.")
    area = _finite_optional(normalized_profile.get("area_hectares"), "Farm area", minimum=0)
    if area is None or area <= 0:
        raise ValueError("Farm area must be greater than zero.")
    normalized_profile["area_hectares"] = area
    land_unit = normalized_profile.get("land_unit")
    if land_unit not in AREA_UNITS:
        raise ValueError("Select a supported land area unit.")
    water = _finite_optional(
        normalized_profile.get("available_irrigation_water_mm"),
        "Available irrigation water",
        minimum=0,
    )
    normalized_profile["available_irrigation_water_mm"] = water
    irrigation_type = normalized_profile.get("irrigation_type")
    if irrigation_type not in IRRIGATION_TYPES:
        raise ValueError("Select a supported irrigation type.")
    soil_ph = _finite_optional(normalized_profile.get("soil_ph"), "Soil pH", minimum=0)
    if soil_ph is not None and soil_ph > 14:
        raise ValueError("Soil pH must be between 0 and 14.")
    moisture = _finite_optional(
        normalized_profile.get("soil_moisture_pct"), "Soil moisture", minimum=0
    )
    if moisture is not None and moisture > 100:
        raise ValueError("Soil moisture must be between 0 and 100 percent.")
    soil_test_date = normalized_profile.get("soil_test_date")
    if soil_test_date:
        try:
            date.fromisoformat(str(soil_test_date))
        except ValueError as error:
            raise ValueError("Soil test date must use YYYY-MM-DD format.") from error
    key = profile_id.strip() if isinstance(profile_id, str) and profile_id.strip() else str(uuid4())
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    timestamp = current.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    previous = profiles.get(key, {})
    normalized_profile.update(
        {
            "profile_id": key,
            "farmer_id": normalized_profile.get("farmer_id"),
            "created_at": previous.get("created_at", timestamp),
            "updated_at": timestamp,
            "village": str(normalized_profile.get("village", "")).strip(),
            "soil_ph": soil_ph,
            "soil_moisture_pct": moisture,
            "measurement_notes": str(normalized_profile.get("measurement_notes", "")).strip(),
        }
    )
    updated = dict(profiles)
    updated[key] = normalized_profile
    return updated, key
def calculate_profit_scenarios(
    *,
    area_acres: float,
    yield_quintals_per_acre: float,
    price_inr_per_quintal: float,
    total_cost: float,
) -> dict[str, Any]:
    """Calculate transparent user-entered crop profit scenarios."""
    for label, value in (
        ("Farm area", area_acres),
        ("Expected yield", yield_quintals_per_acre),
        ("Selling price", price_inr_per_quintal),
        ("Total cost", total_cost),
    ):
        number = _finite_optional(value, label, minimum=0)
        if number is None or (label != "Total cost" and number <= 0):
            raise ValueError(f"{label} must be greater than zero.")
    scenarios = {}
    for name, yield_factor, price_factor in (
        ("Low", 0.85, 0.90),
        ("Normal", 1.0, 1.0),
        ("Best", 1.15, 1.10),
    ):
        yield_value = yield_quintals_per_acre * yield_factor
        price_value = price_inr_per_quintal * price_factor
        production = area_acres * yield_value
        revenue = production * price_value
        profit = revenue - total_cost
        scenarios[name] = {
            "production_quintals": production,
            "selling_price_inr_per_quintal": price_value,
            "revenue": revenue,
            "profit": profit,
        }
    break_even_price = total_cost / (
        area_acres * yield_quintals_per_acre
    )
    return {
        "cost_per_acre": total_cost / area_acres,
        "break_even_price_inr_per_quintal": break_even_price,
        "scenarios": scenarios,
    }


REQUIRED_FACTORS = (
    "soil_compatibility",
    "season_compatibility",
    "district_zone_compatibility",
    "water_suitability",
)


def _finite_optional(value: Any, label: str, *, minimum: float | None = None) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"{label} must be a finite number.") from error
    if not isfinite(number) or (minimum is not None and number < minimum):
        qualifier = f" and at least {minimum:g}" if minimum is not None else ""
        raise ValueError(f"{label} must be finite{qualifier}.")
    return number


def _range_fit(value: float, valid_range: Any, label: str) -> bool | None:
    if valid_range is None:
        return None
    if (
        not isinstance(valid_range, (list, tuple))
        or len(valid_range) != 2
    ):
        raise ValueError(f"{label} range must contain minimum and maximum values.")
    low = _finite_optional(valid_range[0], f"{label} minimum")
    high = _finite_optional(valid_range[1], f"{label} maximum")
    if low is None or high is None or low > high:
        raise ValueError(f"{label} range is invalid.")
    return low <= value <= high


def _configured_match(value: str | None, candidates: Any) -> bool | None:
    if value is None or candidates is None:
        return None
    if not isinstance(candidates, list):
        raise ValueError("Configured crop compatibility values must be lists or null.")
    return value.casefold() in {str(item).casefold() for item in candidates}


def assess_water_suitability(
    crop: dict[str, Any],
    *,
    area_hectares: float,
    irrigation_type: str,
    available_irrigation_water_mm: float | None,
) -> dict[str, Any]:
    """Compare user-estimated seasonal irrigation depth to a verified crop need."""
    area = _finite_optional(area_hectares, "Farm area", minimum=0)
    if area is None or area <= 0:
        raise ValueError("Farm area must be greater than zero.")
    if irrigation_type not in IRRIGATION_TYPES:
        raise ValueError("Select a supported irrigation type.")
    available = _finite_optional(
        available_irrigation_water_mm, "Available irrigation water", minimum=0
    )
    requirement = _finite_optional(
        crop.get("water_requirement_mm"), "Crop water requirement", minimum=0
    )
    source_status = crop.get("verification_status")
    if (
        available is None
        or requirement is None
        or source_status != "VERIFIED"
    ):
        return {
            "status": "Insufficient data",
            "available_irrigation_water_mm": available,
            "crop_water_requirement_mm": None,
            "difference_mm": None,
            "difference_volume_m3": None,
            "irrigation_type": irrigation_type,
            "source_name": crop.get("source_name"),
            "verification_status": source_status,
        }
    difference = available - requirement
    return {
        "status": "Meets configured requirement" if difference >= 0 else "Below configured requirement",
        "available_irrigation_water_mm": available,
        "crop_water_requirement_mm": requirement,
        "difference_mm": difference,
        "difference_volume_m3": difference * area * 10,
        "irrigation_type": irrigation_type,
        "source_name": crop.get("source_name"),
        "verification_status": source_status,
    }


def verified_nutrient_plan(
    crop: dict[str, Any], *, area_hectares: float
) -> dict[str, Any]:
    """Scale cited nutrient rates only when the crop recommendation is verified.

    Rates are nutrient quantities, not commercial fertilizer-product quantities.
    """
    area = _finite_optional(area_hectares, "Farm area", minimum=0)
    if area is None or area <= 0:
        raise ValueError("Farm area must be greater than zero.")
    source = crop.get("fertilizer_recommendations")
    base = {
        "crop_name": crop.get("crop_name"),
        "source_name": crop.get("source_name"),
        "source_url": crop.get("source_url"),
        "source_year": crop.get("source_year"),
        "verification_status": crop.get("verification_status"),
        "area_hectares": area,
        "area_acres": area / HECTARES_PER_ACRE,
        "is_product_quantity": False,
    }
    if (
        not isinstance(source, dict)
        or crop.get("verification_status") != "VERIFIED"
        or source.get("verification_status") != "VERIFIED"
        or not isinstance(source.get("nutrient_rates_kg_per_hectare"), dict)
    ):
        return {**base, "status": "No verified nutrient recommendation", "nutrients": {}}

    rates = source["nutrient_rates_kg_per_hectare"]
    nutrients: dict[str, dict[str, float]] = {}
    for nutrient in ("N", "P2O5", "K2O"):
        rate = _finite_optional(rates.get(nutrient), f"{nutrient} rate", minimum=0)
        if rate is None:
            return {**base, "status": "No complete verified nutrient recommendation", "nutrients": {}}
        nutrients[nutrient] = {
            "rate_kg_per_hectare": rate,
            "rate_kg_per_acre": rate * HECTARES_PER_ACRE,
            "total_kg_for_farm": rate * area,
        }
    return {
        **base,
        "status": "Verified general reference; not soil-test personalized",
        "nutrients": nutrients,
    }


def recommend_farm_crops(
    crops: list[dict[str, Any]],
    *,
    weights: dict[str, float],
    district_id: str,
    agro_climatic_zone_id: str | None,
    soil_group: str | None,
    soil_texture: str | None,
    season: str,
    area_hectares: float,
    irrigation_type: str,
    available_irrigation_water_mm: float | None,
    soil_ph: float | None = None,
    soil_moisture_pct: float | None = None,
    rainfall_forecast_mm: float | None = None,
    mean_temperature_forecast_c: float | None = None,
) -> list[dict[str, Any]]:
    """Rank crops with normalized weighted rules and explicit data gaps.

    A score is withheld unless all required compatibility factors are supported
    by verified crop data. It is a suitability score, never a success probability.
    """
    if not crops:
        return []
    district = district_id.strip()
    if not district:
        raise ValueError("Select a Madhya Pradesh district.")
    selected_season = season.strip()
    if not selected_season:
        raise ValueError("Select a growing season.")
    if irrigation_type not in IRRIGATION_TYPES:
        raise ValueError("Select a supported irrigation type.")
    area = _finite_optional(area_hectares, "Farm area", minimum=0)
    if area is None or area <= 0:
        raise ValueError("Farm area must be greater than zero.")
    irrigation_water = _finite_optional(
        available_irrigation_water_mm, "Available irrigation water", minimum=0
    )
    p_h = _finite_optional(soil_ph, "Soil pH", minimum=0)
    if p_h is not None and p_h > 14:
        raise ValueError("Soil pH must be between 0 and 14.")
    moisture = _finite_optional(soil_moisture_pct, "Soil moisture", minimum=0)
    if moisture is not None and moisture > 100:
        raise ValueError("Soil moisture must be between 0 and 100 percent.")
    rainfall = _finite_optional(rainfall_forecast_mm, "Forecast rainfall", minimum=0)
    temperature = _finite_optional(mean_temperature_forecast_c, "Forecast temperature")

    for factor in REQUIRED_FACTORS:
        if factor not in weights:
            raise ValueError(f"Recommendation weights are missing {factor}.")
    normalized_weights = {
        factor: _finite_optional(value, f"Weight for {factor}", minimum=0)
        for factor, value in weights.items()
    }
    if any(value is None for value in normalized_weights.values()):
        raise ValueError("Recommendation weights must be finite non-negative numbers.")
    if abs(sum(value or 0 for value in normalized_weights.values()) - 1) > 1e-9:
        raise ValueError("Recommendation weights must sum to 1.")

    ranked: list[dict[str, Any]] = []
    for crop in crops:
        crop_name = str(crop.get("crop_name", "")).strip()
        if not crop_name:
            raise ValueError("Every crop record needs a crop_name.")
        crop_status = crop.get("verification_status", "DATA_PENDING")
        factors: dict[str, float | None] = {}
        reasons: list[str] = []
        limitations: list[str] = []
        missing: list[str] = []
        incompatible_season = False

        seasons = crop.get("seasons")
        if not isinstance(seasons, list) or not seasons:
            factors["season_compatibility"] = None
            missing.append("verified crop-season compatibility")
        else:
            season_match = selected_season.casefold() in {
                str(item).casefold() for item in seasons
            }
            factors["season_compatibility"] = float(season_match)
            incompatible_season = not season_match
            if season_match:
                reasons.append(f"Configured for the {selected_season} season")
            else:
                limitations.append(f"Not configured for the {selected_season} season")
            if crop_status != "VERIFIED":
                missing.append("verified crop-season source")

        group_match = _configured_match(soil_group, crop.get("suitable_soil_groups"))
        texture_match = _configured_match(soil_texture, crop.get("suitable_soil_textures"))
        moisture_range = crop.get("soil_moisture_range_pct")
        moisture_fit = (
            None
            if moisture is None or moisture_range is None
            else _range_fit(moisture, moisture_range, "soil moisture")
        )
        soil_matches = [
            float(value)
            for value in (group_match, texture_match, moisture_fit)
            if value is not None
        ]
        factors["soil_compatibility"] = (
            sum(soil_matches) / len(soil_matches) if soil_matches else None
        )
        if factors["soil_compatibility"] is None:
            missing.append("verified soil-group, soil-texture, or soil-moisture compatibility")
        elif factors["soil_compatibility"] == 1:
            reasons.append("Selected soil classification matches configured crop suitability")
        else:
            limitations.append("Selected soil classification does not match all configured soil criteria")

        district_match = _configured_match(
            district, crop.get("suitable_district_ids")
        )
        zone_match = _configured_match(
            agro_climatic_zone_id, crop.get("suitable_agro_climatic_zone_ids")
        )
        location_matches = [value for value in (district_match, zone_match) if value is not None]
        factors["district_zone_compatibility"] = (
            sum(location_matches) / len(location_matches) if location_matches else None
        )
        if factors["district_zone_compatibility"] is None:
            missing.append("verified district/agro-climatic-zone suitability")
        elif factors["district_zone_compatibility"] == 1:
            reasons.append("District or agro-climatic-zone compatibility is configured")
        else:
            limitations.append("District or agro-climatic-zone compatibility is not met")

        water_need = _finite_optional(crop.get("water_requirement_mm"), "Crop water requirement", minimum=0)
        supported_irrigation = crop.get("suitable_irrigation_types")
        if water_need is None or irrigation_water is None:
            factors["water_suitability"] = None
            missing.append("verified crop water requirement and available irrigation-water estimate")
        else:
            water_fit = irrigation_water >= water_need
            irrigation_fit = _configured_match(irrigation_type, supported_irrigation)
            water_checks = [float(water_fit)]
            if irrigation_fit is not None:
                water_checks.append(float(irrigation_fit))
            factors["water_suitability"] = sum(water_checks) / len(water_checks)
            if water_fit:
                reasons.append("Available irrigation-water estimate meets the configured requirement")
            else:
                limitations.append("Available irrigation-water estimate is below the configured requirement")
            if irrigation_fit is False:
                limitations.append("Selected irrigation type is not in the configured suitable types")

        optional_conditions = (
            ("soil_ph_compatibility", p_h, crop.get("soil_ph_range"), "soil pH"),
            ("weather_compatibility", temperature, crop.get("temperature_range_c"), "temperature"),
        )
        for factor, measurement, valid_range, label in optional_conditions:
            fit = None if measurement is None or valid_range is None else _range_fit(measurement, valid_range, label)
            factors[factor] = None if fit is None else float(fit)
            if fit is True:
                reasons.append(f"Entered {label} is within the configured crop range")
            elif fit is False:
                limitations.append(f"Entered {label} is outside the configured crop range")
            elif measurement is not None:
                missing.append(f"verified crop {label} range")

        rainfall_fit = _range_fit(rainfall, crop.get("rainfall_range_mm"), "rainfall") if rainfall is not None else None
        if rainfall_fit is not None:
            weather_values = [factors["weather_compatibility"], float(rainfall_fit)]
            available_weather = [value for value in weather_values if value is not None]
            factors["weather_compatibility"] = sum(available_weather) / len(available_weather)
            if rainfall_fit:
                reasons.append("Entered rainfall scenario is within the configured crop range")
            else:
                limitations.append("Entered rainfall scenario is outside the configured crop range")

        scored_factors = {
            factor: value
            for factor, value in factors.items()
            if value is not None and normalized_weights.get(factor) is not None
        }
        denominator = sum(normalized_weights[factor] for factor in scored_factors)
        score = (
            100 * sum(normalized_weights[factor] * value for factor, value in scored_factors.items()) / denominator
            if denominator > 0
            else None
        )
        sufficient = (
            not incompatible_season
            and crop_status == "VERIFIED"
            and all(factors.get(factor) is not None for factor in REQUIRED_FACTORS)
            and not any(item.startswith("verified ") for item in missing)
        )
        category = (
            "Insufficient data"
            if not sufficient
            else "High suitability"
            if score is not None and score >= 75
            else "Moderate suitability"
            if score is not None and score >= 50
            else "Low suitability"
        )
        if crop_status != "VERIFIED":
            missing.append(f"crop catalog verification status is {crop_status}")
        ranked.append(
            {
                "crop_id": crop.get("crop_id"),
                "crop_name": crop_name,
                "score_percent": round(score, 1) if score is not None and sufficient else None,
                "suitability_category": "Incompatible season" if incompatible_season else category,
                "factors": factors,
                "reasons": reasons,
                "limiting_factors": limitations,
                "missing_information": list(dict.fromkeys(missing)),
                "source_name": crop.get("source_name"),
                "source_url": crop.get("source_url"),
                "source_year": crop.get("source_year"),
                "verification_status": crop_status,
                "score_is_probability": False,
            }
        )
    return sorted(
        ranked,
        key=lambda item: (
            item["suitability_category"] == "Incompatible season",
            item["score_percent"] is None,
            -(item["score_percent"] or 0),
            item["crop_name"].casefold(),
        ),
    )
