from __future__ import annotations

from datetime import date, datetime
from math import isfinite
import re
from typing import Any, Mapping


CROP_ALIASES = {
    "Cotton": ("cotton",),
    "Green Chilli": ("green chilli", "green chili"),
    "Red Chilli": ("chili red", "chilli red", "red chili", "red chilli"),
    "Soybean": ("soybean", "soyabean", "सोयाबीन"),
    "Wheat": ("wheat", "gehu", "गेहूं", "गेहूँ"),
    "Gram": ("gram", "chana", "chickpea", "bengal gram", "चना"),
    "Garlic": ("garlic", "lahsun", "लहसुन"),
}

DISTRICT_ALIASES = {
    "indore": "Indore",
    "ujjain": "Ujjain",
    "dewas": "Dewas",
    "khargoan": "Khargone",
    "west nimar": "Khargone",
    "east nimar": "Khandwa",
}


def _key(value: Any) -> str:
    return re.sub(r"[\W_]+", " ", str(value or "").strip().casefold()).strip()


_CROP_LOOKUP = {
    _key(alias): canonical
    for canonical, aliases in CROP_ALIASES.items()
    for alias in (canonical, *aliases)
}
_CROP_LOOKUP[_key("Bengal Gram(Gram)(Whole)")] = "Gram"


def canonical_crop(value: Any) -> str | None:
    return _CROP_LOOKUP.get(_key(value))


def market_crop_name(value: Any) -> str | None:
    """Canonicalize known crops and preserve exact provider labels for others."""
    text = str(value or "").strip()
    if not text:
        return None
    return canonical_crop(text) or text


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


def _price_per_quintal(value: Any, unit: Any, *, allow_zero: bool = False) -> float:
    amount = float(str(value).replace(",", ""))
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


def _optional_price(value: Any, unit: Any) -> float | None:
    if value in (None, ""):
        return None
    return _price_per_quintal(value, unit, allow_zero=True)


def normalize_market_records(
    records: list[dict[str, Any]],
    *,
    source: str,
    fetched_at: str,
    allowed_districts: list[str],
    allowed_commodities: list[str],
    default_price_unit: str | None = None,
    expected_state: str | None = None,
    source_metadata: Mapping[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    commodity_names = {
        name
        for value in allowed_commodities
        if (name := market_crop_name(value)) is not None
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
            crop = market_crop_name(row.get("commodity") or row.get("crop"))
            district = canonical_district(row.get("district"), allowed_districts)
            market = str(row.get("market") or row.get("market_name") or "").strip()
            raw_state = str(row.get("state") or expected_state or "").strip()
            state = expected_state or raw_state
            if (
                crop not in commodity_names
                or district is None
                or not market
                or (
                    expected_state
                    and (not raw_state or _key(raw_state) != _key(expected_state))
                )
            ):
                raise ValueError("Record is outside the configured state, district, or crop scope.")

            price_unit = row.get("unit") or row.get("price_unit") or default_price_unit
            if not price_unit:
                raise ValueError("Market source did not declare a price unit.")
            modal_value = row.get("modal_price")
            if modal_value is None:
                modal_value = row.get("modal_price_inr_per_quintal")
            modal = _price_per_quintal(modal_value, price_unit)
            minimum = _optional_price(row.get("min_price"), price_unit)
            maximum = _optional_price(row.get("max_price"), price_unit)
            if minimum is not None and minimum > modal:
                raise ValueError("Minimum price exceeds modal price.")
            if maximum is not None and maximum < modal:
                raise ValueError("Maximum price is below modal price.")

            observation_date = _parse_date(
                row.get("date") if row.get("date") is not None else row.get("arrival_date")
            )
            variety = str(row.get("variety") or "").strip()
            grade = str(row.get("grade") or "").strip()
            key = (
                _key(state),
                _key(district),
                _key(market),
                crop,
                _key(variety),
                _key(grade),
                observation_date,
            )
            if key in seen:
                duplicate_count += 1
                continue
            seen.add(key)
            source_values = dict(row)
            item = {
                "state": state,
                "district": district,
                "market": market,
                "commodity": crop,
                "crop": crop,
                "variety": variety,
                "grade": grade,
                "arrival_date": observation_date,
                "date": observation_date,
                "min_price": minimum,
                "max_price": maximum,
                "modal_price": modal,
                "min_price_inr_per_quintal": minimum,
                "max_price_inr_per_quintal": maximum,
                "modal_price_inr_per_quintal": modal,
                "unit": "INR/quintal",
                "price_unit": "INR/quintal",
                "source": source,
                "source_metadata": {
                    "provider_metadata": dict(source_metadata or {}),
                    "source_values": source_values,
                },
                "source_values": source_values,
                "fetched_at": fetched_at,
            }
            arrival = row.get("arrivals", row.get("arrival_quantity"))
            arrival_unit = row.get("arrival_unit", row.get("quantity_unit"))
            if arrival not in (None, "") and arrival_unit:
                arrival_value = float(str(arrival).replace(",", ""))
                if not isfinite(arrival_value) or arrival_value < 0:
                    raise ValueError("Arrival quantity must be finite and non-negative.")
                item["arrival_quantity"] = arrival_value
                item["arrival_unit"] = str(arrival_unit).strip()
            normalized.append(item)
        except (TypeError, ValueError, OverflowError):
            invalid_count += 1

    normalized.sort(
        key=lambda item: (
            item["arrival_date"],
            item["commodity"],
            item["district"],
            item["market"].casefold(),
            item["variety"].casefold(),
            item["grade"].casefold(),
        )
    )
    return normalized, {
        "received_count": len(records),
        "valid_count": len(normalized),
        "invalid_count": invalid_count,
        "duplicate_count": duplicate_count,
    }
