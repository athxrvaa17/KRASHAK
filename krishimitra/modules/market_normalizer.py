from __future__ import annotations

from datetime import date, datetime
from math import isfinite
import re
from typing import Any


CROP_ALIASES = {
    "Soybean": ("soybean", "soyabean", "सोयाबीन"),
    "Wheat": ("wheat", "gehu", "गेहूं", "गेहूँ"),
    "Gram": ("gram", "chana", "chickpea", "bengal gram", "चना"),
    "Garlic": ("garlic", "लहसुन"),
}

DISTRICT_ALIASES = {
    "indore": "Indore",
    "ujjain": "Ujjain",
    "dewas": "Dewas",
}


def _key(value: Any) -> str:
    return re.sub(r"[\W_]+", " ", str(value or "").strip().casefold()).strip()


_CROP_LOOKUP = {
    _key(alias): canonical
    for canonical, aliases in CROP_ALIASES.items()
    for alias in (canonical, *aliases)
}


def canonical_crop(value: Any) -> str | None:
    return _CROP_LOOKUP.get(_key(value))


def canonical_district(value: Any, allowed_districts: list[str]) -> str | None:
    district_key = _key(value)
    for district in allowed_districts:
        if _key(district) == district_key:
            return district
    alias = DISTRICT_ALIASES.get(district_key)
    return alias if alias in allowed_districts else None


def _parse_date(value: Any) -> str:
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    else:
        text = str(value or "").strip()
        parsed = None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        except ValueError:
            pass
        for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S"):
            if parsed is not None:
                break
            try:
                parsed = datetime.strptime(text[:19], pattern).date()
                break
            except ValueError:
                continue
        if parsed is None:
            raise ValueError("Unrecognized market observation date.")
    return parsed.isoformat()


def _price_per_quintal(
    value: Any,
    unit: Any,
    *,
    allow_zero: bool = False,
) -> float:
    amount = float(value)
    if not isfinite(amount) or amount < 0 or (amount == 0 and not allow_zero):
        raise ValueError("Price must be finite and non-negative.")
    normalized_unit = (
        str(unit or "")
        .casefold()
        .replace("₹", "inr")
        .replace("rupees", "inr")
        .replace("rs.", "inr")
        .replace("rs", "inr")
        .replace("per", "/")
        .replace(" ", "")
    )
    if normalized_unit in {
        "inr/quintal",
        "₹/quintal",
        "rs/quintal",
        "rupees/quintal",
        "inr/qtl",
        "₹/qtl",
        "rs/qtl",
    }:
        return amount
    if normalized_unit in {
        "inr/tonne",
        "₹/tonne",
        "rs/tonne",
        "rupees/tonne",
        "inr/metrictonne",
        "₹/metrictonne",
    }:
        return amount / 10
    raise ValueError(f"Unsupported market price unit: {unit!s}.")


def normalize_market_records(
    records: list[dict[str, Any]],
    *,
    source: str,
    fetched_at: str,
    allowed_districts: list[str],
    allowed_commodities: list[str],
    default_price_unit: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    commodity_names = {
        canonical_crop(name)
        for name in allowed_commodities
        if canonical_crop(name) is not None
    }
    normalized = []
    seen = set()
    invalid_count = 0
    duplicate_count = 0
    for row in records:
        if not isinstance(row, dict):
            invalid_count += 1
            continue
        try:
            crop = canonical_crop(row.get("commodity") or row.get("crop"))
            district = canonical_district(
                row.get("district"), allowed_districts
            )
            market = str(row.get("market") or row.get("market_name") or "").strip()
            if crop not in commodity_names or district is None or not market:
                raise ValueError("Record is outside the configured commodity/district scope.")

            price_unit = row.get("price_unit") or row.get("unit") or default_price_unit
            if not price_unit:
                raise ValueError("Market source did not declare a price unit.")
            modal = _price_per_quintal(
                row.get("modal_price") or row.get("modal_price_inr_per_quintal"),
                price_unit,
            )
            minimum = row.get("min_price")
            maximum = row.get("max_price")
            minimum = (
                _price_per_quintal(minimum, price_unit, allow_zero=True)
                if minimum not in (None, "")
                else None
            )
            maximum = (
                _price_per_quintal(maximum, price_unit, allow_zero=True)
                if maximum not in (None, "")
                else None
            )
            if (
                minimum is not None
                and (not isfinite(minimum) or minimum < 0 or minimum > modal)
            ):
                raise ValueError("Minimum price is invalid or exceeds modal price.")
            if (
                maximum is not None
                and (not isfinite(maximum) or maximum < modal)
            ):
                raise ValueError("Maximum price is invalid or below modal price.")

            observation_date = _parse_date(row.get("date", row.get("arrival_date")))
            variety = str(row.get("variety") or "").strip()
            grade = str(row.get("grade") or "").strip()
            key = (
                observation_date,
                crop,
                district,
                market.casefold(),
                variety.casefold(),
                grade.casefold(),
            )
            if key in seen:
                duplicate_count += 1
                continue
            seen.add(key)
            item = {
                "date": observation_date,
                "crop": crop,
                "district": district,
                "market": market,
                "variety": variety,
                "grade": grade,
                "min_price_inr_per_quintal": minimum,
                "max_price_inr_per_quintal": maximum,
                "modal_price_inr_per_quintal": modal,
                "price_unit": "INR/quintal",
                "source": source,
                "fetched_at": fetched_at,
            }
            arrival = row.get("arrivals", row.get("arrival_quantity"))
            arrival_unit = row.get("arrival_unit", row.get("quantity_unit"))
            if arrival not in (None, "") and arrival_unit:
                arrival_value = float(arrival)
                if isfinite(arrival_value) and arrival_value >= 0:
                    item["arrival_quantity"] = arrival_value
                    item["arrival_unit"] = str(arrival_unit).strip()
            normalized.append(item)
        except (TypeError, ValueError, OverflowError):
            invalid_count += 1

    normalized.sort(
        key=lambda item: (
            item["date"],
            item["crop"],
            item["district"],
            item["market"].casefold(),
        )
    )
    return normalized, {
        "received_count": len(records),
        "valid_count": len(normalized),
        "invalid_count": invalid_count,
        "duplicate_count": duplicate_count,
    }
