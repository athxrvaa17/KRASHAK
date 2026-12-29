from __future__ import annotations

from datetime import date, datetime
from math import isfinite
from typing import TypedDict


HINDI_AGRICULTURAL_TERMS = {
    "crop": "फसल",
    "district": "ज़िला",
    "fertilizer_dose": "उर्वरक मात्रा",
    "irrigation_requirement": "सिंचाई की आवश्यकता",
    "mandi": "मंडी",
    "water": "जल",
    "distance": "दूरी",
    "date": "तारीख",
}

MP_CONFIGURATION_PROVENANCE = "User-entered configuration; not independently verified."


class DistrictConfiguration(TypedDict):
    crops: list[str]
    mandis: list[str]
    provenance: str


class MPDistrictConfiguration(TypedDict):
    provenance: str
    districts: dict[str, DistrictConfiguration]


def format_indian_number(value: int | float, decimals: int = 0) -> str:
    """Format a number with Indian lakh/crore digit grouping."""
    if not isinstance(decimals, int) or isinstance(decimals, bool) or decimals < 0:
        raise ValueError("Decimal places must be a non-negative integer.")
    amount = float(value)
    if not isfinite(amount):
        raise ValueError("Number must be finite.")
    rendered = f"{abs(amount):.{decimals}f}"
    whole, separator, fraction = rendered.partition(".")
    if len(whole) > 3:
        groups = [whole[-3:]]
        prefix = whole[:-3]
        while prefix:
            groups.insert(0, prefix[-2:])
            prefix = prefix[:-2]
        whole = ",".join(groups)
    sign = "-" if amount < 0 else ""
    return f"{sign}{whole}{separator}{fraction}" if decimals else f"{sign}{whole}"


def format_inr(value: int | float, decimals: int = 0) -> str:
    """Format an INR amount with the rupee symbol and Indian digit grouping."""
    amount = float(value)
    if not isfinite(amount):
        raise ValueError("Currency amount must be finite.")
    sign = "-" if amount < 0 else ""
    return f"{sign}₹{format_indian_number(abs(amount), decimals)}"


def format_indian_date(value: date | datetime | str) -> str:
    """Format a date for display as DD/MM/YYYY without changing stored values."""
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    else:
        parsed = date.fromisoformat(str(value)[:10])
    return parsed.strftime("%d/%m/%Y")


def empty_mp_district_configuration() -> MPDistrictConfiguration:
    """Return an empty configuration rather than implying verified MP records."""
    return {"provenance": MP_CONFIGURATION_PROVENANCE, "districts": {}}


def set_mp_district_configuration(
    configuration: MPDistrictConfiguration,
    district: str,
    crops: list[str],
    mandis: list[str],
) -> MPDistrictConfiguration:
    """Add or replace one user-entered district configuration."""
    district_name = district.strip()
    if not district_name:
        raise ValueError("Enter a district name.")
    cleaned_crops = sorted({crop.strip() for crop in crops if crop.strip()})
    cleaned_mandis = sorted({mandi.strip() for mandi in mandis if mandi.strip()})
    districts = dict(configuration["districts"])
    districts[district_name] = {
        "crops": cleaned_crops,
        "mandis": cleaned_mandis,
        "provenance": MP_CONFIGURATION_PROVENANCE,
    }
    return {"provenance": MP_CONFIGURATION_PROVENANCE, "districts": districts}
