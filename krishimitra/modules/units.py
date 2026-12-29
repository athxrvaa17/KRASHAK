from __future__ import annotations

from dataclasses import dataclass
from math import isfinite


AREA_UNITS = ("Hectare", "Acre", "Bigha", "Biswa")
WEIGHT_UNITS = ("Kilogram", "Quintal", "Metric Tonne")
LOCAL_AREA_UNITS = ("Bigha", "Biswa")

HECTARES_PER_ACRE = 0.40468564224
KILOGRAMS_PER_WEIGHT_UNIT = {
    "Kilogram": 1.0,
    "Quintal": 100.0,
    "Metric Tonne": 1000.0,
}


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
