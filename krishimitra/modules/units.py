from __future__ import annotations

from dataclasses import dataclass
from math import isfinite


AREA_UNITS = ("Hectare", "Acre", "Bigha", "Biswa")
WEIGHT_UNITS = ("Kilogram", "Quintal", "Metric Tonne")
LOCAL_AREA_UNITS = ("Bigha", "Biswa")
FERTILIZER_UNITS = ("Kilogram/Acre", "Kilogram/Hectare", "Gram/Acre")
WATER_UNITS = ("Litre", "Cubic Metre")
DISTANCE_UNITS = ("Kilometre", "Metre")

HECTARES_PER_ACRE = 0.40468564224
KILOGRAMS_PER_WEIGHT_UNIT = {
    "Kilogram": 1.0,
    "Quintal": 100.0,
    "Metric Tonne": 1000.0,
}
KILOGRAMS_PER_HECTARE_PER_FERTILIZER_UNIT = {
    "Kilogram/Acre": 1 / HECTARES_PER_ACRE,
    "Kilogram/Hectare": 1.0,
    "Gram/Acre": 0.001 / HECTARES_PER_ACRE,
}
LITRES_PER_WATER_UNIT = {"Litre": 1.0, "Cubic Metre": 1000.0}
METRES_PER_DISTANCE_UNIT = {"Kilometre": 1000.0, "Metre": 1.0}


@dataclass(frozen=True)
class LocalAreaConversion:
    unit: str
    district: str
    village: str
    hectares_per_unit: float
    source: str
    verified: bool


def area_to_hectares(
    value: float,
    unit: str,
    *,
    local_conversion: LocalAreaConversion | None = None,
) -> float:
    """Convert land area to hectares without assuming a regional Bigha/Biswa size."""
    amount = float(value)
    if not isfinite(amount) or amount < 0:
        raise ValueError("Area must be a finite, non-negative number.")
    if unit == "Hectare":
        return amount
    if unit == "Acre":
        return amount * HECTARES_PER_ACRE
    if unit not in LOCAL_AREA_UNITS:
        raise ValueError(f"Unsupported land area unit: {unit}.")
    if local_conversion is None:
        raise ValueError(f"A verified locality-specific {unit} conversion is required.")
    if local_conversion.unit != unit:
        raise ValueError(f"The verified conversion must be for {unit}.")
    if not local_conversion.verified:
        raise ValueError(f"The {unit} conversion must be verified before use.")
    if not local_conversion.district.strip() or not local_conversion.village.strip():
        raise ValueError("District and village are required for a local area conversion.")
    if not local_conversion.source.strip():
        raise ValueError("A verification source is required for a local area conversion.")
    factor = float(local_conversion.hectares_per_unit)
    if not isfinite(factor) or factor <= 0:
        raise ValueError("Hectares per local unit must be a finite, positive number.")
    return amount * factor


def convert_weight(value: float, from_unit: str, to_unit: str) -> float:
    """Convert a weight among kilograms, quintals, and metric tonnes."""
    amount = float(value)
    if not isfinite(amount) or amount < 0:
        raise ValueError("Weight must be a finite, non-negative number.")
    try:
        kilograms_per_from_unit = KILOGRAMS_PER_WEIGHT_UNIT[from_unit]
        kilograms_per_to_unit = KILOGRAMS_PER_WEIGHT_UNIT[to_unit]
    except KeyError as error:
        raise ValueError(f"Unsupported weight unit: {error.args[0]}.") from error
    return amount * kilograms_per_from_unit / kilograms_per_to_unit


def convert_fertilizer_rate(value: float, from_unit: str, to_unit: str) -> float:
    """Convert a fertilizer application rate through the canonical kg/hectare unit."""
    amount = float(value)
    if not isfinite(amount) or amount < 0:
        raise ValueError("Fertilizer rate must be a finite, non-negative number.")
    try:
        kilograms_per_hectare_from = KILOGRAMS_PER_HECTARE_PER_FERTILIZER_UNIT[from_unit]
        kilograms_per_hectare_to = KILOGRAMS_PER_HECTARE_PER_FERTILIZER_UNIT[to_unit]
    except KeyError as error:
        raise ValueError(f"Unsupported fertilizer rate unit: {error.args[0]}.") from error
    return amount * kilograms_per_hectare_from / kilograms_per_hectare_to


def convert_water_volume(value: float, from_unit: str, to_unit: str) -> float:
    """Convert water volume between litres and cubic metres."""
    amount = float(value)
    if not isfinite(amount) or amount < 0:
        raise ValueError("Water volume must be a finite, non-negative number.")
    try:
        litres_per_from_unit = LITRES_PER_WATER_UNIT[from_unit]
        litres_per_to_unit = LITRES_PER_WATER_UNIT[to_unit]
    except KeyError as error:
        raise ValueError(f"Unsupported water unit: {error.args[0]}.") from error
    return amount * litres_per_from_unit / litres_per_to_unit


def irrigation_requirement(
    area_hectares: float,
    depth_millimetres: float,
    water_unit: str = "Cubic Metre",
) -> float:
    """Return irrigation volume; 1 mm over 1 hectare equals 10 cubic metres."""
    area = float(area_hectares)
    depth = float(depth_millimetres)
    if not isfinite(area) or area < 0:
        raise ValueError("Irrigated area must be a finite, non-negative number.")
    if not isfinite(depth) or depth < 0:
        raise ValueError("Irrigation depth must be a finite, non-negative number.")
    cubic_metres = area * depth * 10
    return convert_water_volume(cubic_metres, "Cubic Metre", water_unit)


def convert_distance(value: float, from_unit: str, to_unit: str) -> float:
    """Convert distance between metres and kilometres."""
    amount = float(value)
    if not isfinite(amount) or amount < 0:
        raise ValueError("Distance must be a finite, non-negative number.")
    try:
        metres_per_from_unit = METRES_PER_DISTANCE_UNIT[from_unit]
        metres_per_to_unit = METRES_PER_DISTANCE_UNIT[to_unit]
    except KeyError as error:
        raise ValueError(f"Unsupported distance unit: {error.args[0]}.") from error
    return amount * metres_per_from_unit / metres_per_to_unit
