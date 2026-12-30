from krishimitra.modules.crop_recommendation import estimate_profit
from krishimitra.modules.market_normalizer import normalize_market_records
from krishimitra.modules.sell_or_store import compare_sell_or_store


def test_market_price_normalization_feeds_profit_and_storage_as_per_quintal():
    quotes, _ = normalize_market_records(
        [
            {
                "date": "2026-11-14",
                "commodity": "Wheat",
                "district": "Indore",
                "market": "Official market",
                "modal_price": 26000,
                "price_unit": "INR/tonne",
            }
        ],
        source="provider",
        fetched_at="2026-11-14T12:00:00+00:00",
        allowed_districts=["Indore"],
        allowed_commodities=["Wheat"],
    )
    crop = {
        "expected_yield_metric_tonnes_per_hectare": 2,
        "cost_per_ha": 1000,
        "price_inr_per_quintal": 1,
    }
    quote = quotes[0]["modal_price_inr_per_quintal"]
    profit = estimate_profit(
        crop,
        area_ha=1,
        price_per_quintal=quote,
    )
    storage = compare_sell_or_store(
        quantity_quintals=10,
        current_price=quote,
        future_price=quote,
        storage_days=0,
        storage_cost_per_quintal_day=0,
        loss_fraction=0,
    )
    assert quote == 2600
    assert profit["production_quintals"] == 20
    assert profit["revenue"] == 52000
    assert storage["sell_now"] == 26000
