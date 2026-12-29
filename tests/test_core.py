import unittest

from krishimitra.modules.crop_health import get_guidance
from krishimitra.modules.crop_recommendation import estimate_profit, recommend_crops
from krishimitra.modules.finance import summarize_finances
from krishimitra.modules.mandi import build_demo_forecast, latest_price
from krishimitra.modules.machinery import filter_machinery
from krishimitra.modules.sell_or_store import compare_sell_or_store
from krishimitra.modules.storage import search_storage


class CoreLogicTests(unittest.TestCase):
    def test_crop_ranking_rewards_all_three_matches(self):
        rows = [
            {"crop": "A", "soil_types": "Loamy", "season": "Rabi", "water_need_mm": 300},
            {"crop": "B", "soil_types": "Sandy", "season": "Kharif", "water_need_mm": 900},
        ]
        result = recommend_crops(rows, soil="Loamy", season="Rabi", water_mm=450)
        self.assertEqual(result[0]["crop"], "A")
        self.assertEqual(result[0]["score"], 3)

    def test_profit_formula_and_input_validation(self):
        crop = {"expected_yield_t_ha": 2, "cost_per_ha": 1000, "price_per_tonne": 500}
        estimate = estimate_profit(crop, area_ha=2, yield_factor=0.5)
        self.assertEqual(estimate["revenue"], 1000)
        self.assertEqual(estimate["gross_margin"], -1000)
        with self.assertRaises(ValueError):
            estimate_profit(crop, area_ha=0)

    def test_forecast_uses_recent_mean_and_latest_price(self):
        observations = [
            {"date": "2025-01-01 00:00:00", "modal_price_inr_per_quintal": 10},
            {"date": "2025-01-08 00:00:00", "modal_price_inr_per_quintal": 20},
        ]
        self.assertEqual(latest_price(observations), 20)
        forecast = build_demo_forecast(observations, days=2)
        self.assertEqual(forecast[0]["baseline_price_inr_per_quintal"], 15)
        self.assertEqual(forecast[1]["date"], "2025-01-10")

    def test_sell_store_accounts_for_loss_and_storage_cost(self):
        result = compare_sell_or_store(
            quantity_quintals=10, current_price=100, future_price=120,
            storage_days=5, storage_cost_per_quintal_day=1, loss_fraction=0.1,
        )
        self.assertEqual(result["sell_now"], 1000)
        self.assertEqual(result["store_net"], 1030)
        self.assertIn("Store", result["recommendation"])
        with self.assertRaises(ValueError):
            compare_sell_or_store(
                quantity_quintals=1, current_price=1, future_price=1,
                storage_days=1, storage_cost_per_quintal_day=1, loss_fraction=1.1,
            )

    def test_search_health_finance_helpers(self):
        facilities = [{"district": "Jaipur", "crops": "Wheat,Chickpea", "rate_inr_per_quintal_month": 80}]
        self.assertEqual(len(search_storage(facilities, district="jaipur", crop="Wheat", max_rate=100)), 1)
        self.assertEqual(filter_machinery([{"district": "Kota"}], district="Kota"), [{"district": "Kota"}])
        self.assertIn("agriculture expert", get_guidance("yellow leaves")["next_steps"])
        summary = summarize_finances([
            {"type": "Income", "amount_inr": 500},
            {"type": "Expense", "amount_inr": 120},
        ])
        self.assertEqual(summary, {"income": 500.0, "expenses": 120.0, "net": 380.0})


if __name__ == "__main__":
    unittest.main()
