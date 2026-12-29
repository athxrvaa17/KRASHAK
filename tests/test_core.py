import unittest

from krishimitra.modules.crop_health import get_guidance
from krishimitra.modules.agronomy import (
    AGRONOMY_SAMPLE_PROVENANCE,
    SOIL_PROFILE_PROVENANCE,
    input_cost_breakdown,
    nutrient_requirements,
    save_district_soil_profile,
)
from krishimitra.modules.crop_recommendation import estimate_profit, recommend_crops
from krishimitra.modules.finance import summarize_finances
from krishimitra.modules.mandi import build_demo_forecast, latest_price
from krishimitra.modules.machinery import filter_machinery
from krishimitra.modules.regional import (
    empty_mp_district_configuration,
    format_indian_date,
    format_indian_number,
    format_inr,
    set_mp_district_configuration,
)
from krishimitra.modules.sell_or_store import compare_sell_or_store
from krishimitra.modules.storage import search_storage
from krishimitra.modules.units import (
    LocalAreaConversion,
    area_to_hectares,
    convert_distance,
    convert_fertilizer_rate,
    convert_water_volume,
    convert_weight,
    irrigation_requirement,
)


class CoreLogicTests(unittest.TestCase):
    def test_crop_ranking_rewards_all_three_matches(self):
        rows = [
            {"crop": "A", "soil_types": "Loamy", "season": "Rabi", "water_need_mm": 300},
            {"crop": "B", "soil_types": "Sandy", "season": "Kharif", "water_need_mm": 900},
        ]
        result = recommend_crops(rows, soil="Loamy", season="Rabi", water_mm=450)
        self.assertEqual(result[0]["crop"], "A")
        self.assertEqual(result[0]["score"], 3)

    def test_crop_suitability_uses_seasonal_soil_water_and_weather_inputs(self):
        crops = [
            {
                "crop": "Flexible crop",
                "soil_types": "Loamy",
                "seasons": "Rabi,Zaid",
                "water_need_mm": 300,
                "soil_ph_min": 6,
                "soil_ph_max": 7.5,
                "soil_moisture_min_pct": 10,
                "soil_moisture_max_pct": 30,
                "temperature_min_c": 10,
                "temperature_max_c": 25,
            },
            {
                "crop": "Dry-season crop",
                "soil_types": "Sandy",
                "seasons": "Kharif",
                "water_need_mm": 500,
                "soil_ph_min": 5,
                "soil_ph_max": 6,
                "soil_moisture_min_pct": 5,
                "soil_moisture_max_pct": 15,
                "temperature_min_c": 25,
                "temperature_max_c": 35,
            },
        ]
        result = recommend_crops(
            crops,
            soil="Loamy",
            season="Zaid",
            water_mm=100,
            rainfall_mm=200,
            soil_ph=7,
            soil_moisture_pct=20,
            weather_temperature_c=22,
        )
        self.assertEqual(result[0]["crop"], "Flexible crop")
        self.assertEqual(result[0]["score"], 6)
        self.assertEqual(result[0]["criteria_count"], 6)
        self.assertEqual(result[0]["available_water_mm"], 300)
        self.assertIn("includes 200 mm user-entered forecast rain", result[0]["reasons"])
        with self.assertRaisesRegex(ValueError, "finite and non-negative"):
            recommend_crops(
                crops, soil="Loamy", season="Zaid", water_mm=-10, rainfall_mm=20
            )
        dry_scenario = recommend_crops(
            crops,
            soil="Loamy",
            season="Zaid",
            water_mm=100,
            rainfall_mm=0,
            soil_ph=7,
            soil_moisture_pct=20,
            weather_temperature_c=22,
        )
        self.assertEqual(dry_scenario[0]["score"], 5)

    def test_district_soil_profile_is_user_entered_and_validated(self):
        profile = save_district_soil_profile(
            {},
            district=" Sehore ",
            soil_type="Loamy",
            soil_ph=7.1,
            soil_moisture_pct=22,
            source_notes="Example soil test",
        )
        self.assertEqual(profile["Sehore"]["soil_ph"], 7.1)
        self.assertEqual(profile["Sehore"]["soil_moisture_pct"], 22)
        self.assertEqual(profile["Sehore"]["provenance"], SOIL_PROFILE_PROVENANCE)
        with self.assertRaisesRegex(ValueError, "source or measurement notes"):
            save_district_soil_profile(
                {}, district="Sehore", soil_type="Loamy", soil_ph=None,
                soil_moisture_pct=None, source_notes="",
            )
        with self.assertRaisesRegex(ValueError, "between 0 and 14"):
            save_district_soil_profile(
                {}, district="Sehore", soil_type="Loamy", soil_ph=15,
                soil_moisture_pct=None, source_notes="Soil test",
            )

    def test_npk_planning_quantities_scale_with_hectares(self):
        crop = {
            "nitrogen_kg_per_ha": 100,
            "phosphate_kg_per_ha": 50,
            "potash_kg_per_ha": 40,
        }
        result = nutrient_requirements(crop, 2.5)
        self.assertEqual(result["N_kg_total"], 250)
        self.assertEqual(result["P2O5_kg_total"], 125)
        self.assertEqual(result["K2O_kg_total"], 100)
        with self.assertRaisesRegex(ValueError, "non-negative"):
            nutrient_requirements({**crop, "nitrogen_kg_per_ha": -1}, 1)

    def test_input_cost_components_fit_within_existing_all_in_cost(self):
        crop = {
            "cost_per_ha": 48000,
            "seed_cost_inr_per_ha": 3500,
            "fertilizer_cost_inr_per_ha": 12000,
            "pesticide_cost_inr_per_ha": 4500,
        }
        result = input_cost_breakdown(crop, 2)
        self.assertEqual(result["inputs"]["Seed"], 7000)
        self.assertEqual(result["other_cost"], 56000)
        self.assertEqual(result["total_cost"], 96000)
        self.assertEqual(AGRONOMY_SAMPLE_PROVENANCE, "Synthetic demonstration assumption; not verified agronomic guidance.")
        with self.assertRaisesRegex(ValueError, "exceed"):
            input_cost_breakdown({**crop, "seed_cost_inr_per_ha": 50000}, 1)

    def test_profit_formula_and_input_validation(self):
        crop = {
            "expected_yield_metric_tonnes_per_hectare": 2,
            "cost_per_ha": 1000,
            "price_inr_per_quintal": 50,
        }
        estimate = estimate_profit(crop, area_ha=2, yield_factor=0.5)
        self.assertEqual(estimate["production_metric_tonnes"], 2)
        self.assertEqual(estimate["production_quintals"], 20)
        self.assertEqual(estimate["revenue"], 1000)
        self.assertEqual(estimate["gross_margin"], -1000)
        with self.assertRaises(ValueError):
            estimate_profit(crop, area_ha=0)

    def test_land_area_conversion_requires_verified_local_factor(self):
        self.assertAlmostEqual(area_to_hectares(2, "Acre"), 0.80937128448)
        with self.assertRaisesRegex(ValueError, "verified locality-specific"):
            area_to_hectares(2, "Bigha")
        unverified = LocalAreaConversion(
            unit="Biswa",
            district="Sehore",
            village="Example village",
            hectares_per_unit=0.01,
            source="Local record",
            verified=False,
        )
        with self.assertRaisesRegex(ValueError, "must be verified"):
            area_to_hectares(10, "Biswa", local_conversion=unverified)
        verified = LocalAreaConversion(
            unit="Bigha",
            district="Sehore",
            village="Example village",
            hectares_per_unit=0.2,
            source="Local land record",
            verified=True,
        )
        self.assertEqual(area_to_hectares(5, "Bigha", local_conversion=verified), 1.0)
        with self.assertRaisesRegex(ValueError, "must be for Biswa"):
            area_to_hectares(5, "Biswa", local_conversion=verified)
        verified_biswa = LocalAreaConversion(
            unit="Biswa",
            district="Sehore",
            village="Example village",
            hectares_per_unit=0.01,
            source="Local land record",
            verified=True,
        )
        self.assertEqual(
            area_to_hectares(100, "Biswa", local_conversion=verified_biswa),
            1.0,
        )

    def test_weight_conversions_use_standard_metric_relationships(self):
        self.assertEqual(convert_weight(1, "Metric Tonne", "Quintal"), 10)
        self.assertEqual(convert_weight(250, "Kilogram", "Quintal"), 2.5)
        self.assertEqual(convert_weight(3, "Quintal", "Kilogram"), 300)

    def test_fertilizer_rates_convert_through_kg_per_hectare(self):
        self.assertAlmostEqual(
            convert_fertilizer_rate(1, "Kilogram/Acre", "Kilogram/Hectare"),
            1 / 0.40468564224,
        )
        self.assertAlmostEqual(
            convert_fertilizer_rate(1000, "Gram/Acre", "Kilogram/Hectare"),
            1 / 0.40468564224,
        )
        self.assertAlmostEqual(
            convert_fertilizer_rate(2.47105381467, "Kilogram/Hectare", "Kilogram/Acre"),
            1,
            places=9,
        )
        with self.assertRaisesRegex(ValueError, "finite, non-negative"):
            convert_fertilizer_rate(-1, "Kilogram/Acre", "Kilogram/Hectare")

    def test_water_volume_and_irrigation_requirement(self):
        self.assertEqual(convert_water_volume(1, "Cubic Metre", "Litre"), 1000)
        self.assertEqual(convert_water_volume(5000, "Litre", "Cubic Metre"), 5)
        self.assertEqual(irrigation_requirement(2, 25), 500)
        self.assertEqual(irrigation_requirement(2, 25, "Litre"), 500000)
        with self.assertRaisesRegex(ValueError, "Irrigated area"):
            irrigation_requirement(-1, 25)

    def test_distance_conversions(self):
        self.assertEqual(convert_distance(3, "Kilometre", "Metre"), 3000)
        self.assertEqual(convert_distance(750, "Metre", "Kilometre"), 0.75)
        with self.assertRaisesRegex(ValueError, "Unsupported distance"):
            convert_distance(1, "Mile", "Metre")

    def test_indian_display_formats_keep_explicit_presentation_rules(self):
        self.assertEqual(format_indian_number(1234567), "12,34,567")
        self.assertEqual(format_indian_number(123456.5, 2), "1,23,456.50")
        self.assertEqual(format_inr(100000), "₹1,00,000")
        self.assertEqual(format_inr(-1234.5, 2), "-₹1,234.50")
        self.assertEqual(format_indian_date("2025-03-05"), "05/03/2025")

    def test_mp_district_configuration_starts_empty_and_marks_user_entries(self):
        configuration = empty_mp_district_configuration()
        self.assertEqual(configuration["districts"], {})
        updated = set_mp_district_configuration(
            configuration,
            "  Sehore ",
            ["Wheat", "Wheat"],
            ["Demo mandi", " Demo mandi "],
        )
        self.assertEqual(updated["districts"]["Sehore"]["crops"], ["Wheat"])
        self.assertEqual(updated["districts"]["Sehore"]["mandis"], ["Demo mandi"])
        self.assertIn("not independently verified", updated["districts"]["Sehore"]["provenance"])
        with self.assertRaisesRegex(ValueError, "district name"):
            set_mp_district_configuration(configuration, " ", [], [])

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
