from krishimitra.modules.market_normalizer import (
    canonical_crop,
    canonical_district,
    normalize_market_records,
)


def test_normalizes_aliases_dates_and_tonne_prices_to_quintals():
    rows = [
        {
            "arrival_date": "14/11/2026",
            "commodity": "Soyabean",
            "district": "INDORE",
            "market": "Example market",
            "variety": "Yellow",
            "grade": "FAQ",
            "min_price": 49000,
            "modal_price": 51000,
            "max_price": 53000,
            "price_unit": "₹/tonne",
        }
    ]
    normalized, stats = normalize_market_records(
        rows,
        source="provider",
        fetched_at="2026-11-14T12:00:00+00:00",
        allowed_districts=["Indore", "Ujjain", "Dewas"],
        allowed_commodities=["Soybean", "Wheat", "Gram", "Garlic"],
    )

    assert normalized[0]["crop"] == "Soybean"
    assert normalized[0]["district"] == "Indore"
    assert normalized[0]["date"] == "2026-11-14"
    assert normalized[0]["modal_price_inr_per_quintal"] == 5100
    assert normalized[0]["min_price_inr_per_quintal"] == 4900
    assert normalized[0]["max_price_inr_per_quintal"] == 5300
    assert normalized[0]["price_unit"] == "INR/quintal"
    assert stats == {
        "received_count": 1,
        "valid_count": 1,
        "invalid_count": 0,
        "duplicate_count": 0,
    }


def test_deduplicates_alias_records_and_rejects_invalid_units_and_scope():
    row = {
        "date": "2026-11-14",
        "commodity": "Gram",
        "district": "Dewas",
        "market": "Example market",
        "modal_price": 5000,
        "price_unit": "INR/quintal",
    }
    normalized, stats = normalize_market_records(
        [
            row,
            {**row, "commodity": "Chana"},
            {**row, "price_unit": "INR/kg"},
            {**row, "district": "Bhopal"},
            {**row, "modal_price": "not-a-price"},
        ],
        source="provider",
        fetched_at="2026-11-14T12:00:00+00:00",
        allowed_districts=["Indore", "Ujjain", "Dewas"],
        allowed_commodities=["Soybean", "Wheat", "Gram", "Garlic"],
    )

    assert len(normalized) == 1
    assert stats == {
        "received_count": 5,
        "valid_count": 1,
        "invalid_count": 3,
        "duplicate_count": 1,
    }


def test_aliases_and_configured_district_scope_are_explicit():
    assert canonical_crop("Gehu") == "Wheat"
    assert canonical_crop("CHANA") == "Gram"
    assert canonical_crop("सोयाबीन") == "Soybean"
    assert canonical_crop("Lahsun") == "Garlic"
    assert canonical_crop("लहसुन") == "Garlic"
    assert canonical_district("indore", ["Indore", "Dewas"]) == "Indore"
    assert canonical_district("Ujjain", ["Indore", "Dewas"]) is None


def test_arrivals_are_retained_only_with_an_explicit_unit():
    row = {
        "date": "2026-11-14",
        "commodity": "Wheat",
        "district": "Ujjain",
        "market": "Example market",
        "modal_price": 2600,
        "arrivals": 12.5,
    }
    normalized, _ = normalize_market_records(
        [row, {**row, "market": "Other market", "arrival_unit": "tonne"}],
        source="provider",
        fetched_at="2026-11-14T12:00:00+00:00",
        allowed_districts=["Indore", "Ujjain", "Dewas"],
        allowed_commodities=["Soybean", "Wheat", "Gram", "Garlic"],
        default_price_unit="INR/quintal",
    )
    assert "arrival_quantity" not in normalized[0]
    assert normalized[1]["arrival_quantity"] == 12.5
    assert normalized[1]["arrival_unit"] == "tonne"


def test_dharun_fields_keep_state_source_metadata_and_distinct_grades():
    rows = [
        {
            "state": "Madhya Pradesh",
            "district": "Indore",
            "market": "Market returned by API",
            "commodity": "Soyabean",
            "variety": "Yellow",
            "grade": grade,
            "date": "2026-12-30",
            "min_price": "5,600",
            "max_price": 5800,
            "modal_price": 5700,
        }
        for grade in ("FAQ", "Other")
    ]
    metadata = {"source": {"name": "AGMARKNET source", "url": "https://example.test"}}
    normalized, stats = normalize_market_records(
        rows,
        source="Dharun India API",
        fetched_at="2026-12-30T12:00:00Z",
        allowed_districts=["Indore", "Ujjain", "Dewas"],
        allowed_commodities=["Soybean", "Wheat", "Gram", "Garlic"],
        default_price_unit="INR/quintal",
        expected_state="Madhya Pradesh",
        source_metadata=metadata,
    )
    assert len(normalized) == 2
    assert {row["grade"] for row in normalized} == {"FAQ", "Other"}
    assert normalized[0]["state"] == "Madhya Pradesh"
    assert normalized[0]["arrival_date"] == "2026-12-30"
    assert normalized[0]["min_price"] == 5600
    assert normalized[0]["unit"] == "INR/quintal"
    assert normalized[0]["source_metadata"]["provider_metadata"] == metadata
    assert normalized[0]["source_values"]["commodity"] == "Soyabean"
    assert stats["valid_count"] == 2
