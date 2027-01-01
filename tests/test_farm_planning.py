import unittest
import tempfile
from pathlib import Path
import gc
import shutil

from streamlit.testing.v1 import AppTest

from krishimitra.modules.farm_planning import (
    assess_water_suitability,
    calculate_profit_scenarios,
    load_farm_planning_data,
    recommend_farm_crops,
    save_farm_profile,
    verified_nutrient_plan,
)
from krishimitra.modules.crop_calendar import (
    get_crop_calendar_entries,
    load_crop_calendar,
)
from krishimitra.modules.farm_profile_store import FarmProfileStore


class FarmPlanningTests(unittest.TestCase):
    @staticmethod
    def _farm_plan_app():
        import streamlit as st

        from krishimitra.modules.farm_plan_ui import render_farm_plan
        from krishimitra.modules.units import AREA_UNITS, area_to_hectares

        defaults = {
            "farm_profiles": {},
            "farm_profile_selected": "Current inputs",
            "farm_active_profile_id": None,
            "farm_district": "Select district",
            "farm_village": "",
            "farm_soil_group": "Other / Unknown",
            "farm_soil_texture": "Other / Unknown",
            "farm_soil_data_source": "Unknown",
            "farm_measurement_notes": "",
            "farm_area_unit": "Acre",
            "farm_area_value": 2.0,
            "farm_season": "Rabi",
            "farm_irrigation_type": "Rainfed",
            "farm_water": 0.0,
            "farm_include_weather": False,
        }
        for key, value in defaults.items():
            st.session_state.setdefault(key, value)

        def area_input(label, *, key_prefix, default_value):
            unit = st.selectbox("Land area unit", AREA_UNITS, key=f"{key_prefix}_unit")
            value = st.number_input(
                label,
                min_value=0.1,
                max_value=500.0,
                step=0.1,
                value=default_value,
                key=f"{key_prefix}_value",
            )
            return area_to_hectares(value, unit)

        render_farm_plan(area_input=area_input)

    def test_farm_plan_ui_renders_pending_data_without_crashing(self):
        app = AppTest.from_function(self._farm_plan_app).run()
        self.assertFalse(app.exception)
        app.selectbox(key="farm_district").select("Indore").run()
        self.assertFalse(app.exception)
        app.session_state["farm_district"] = "Indore"
        app.button(key="save_farm_profile").click().run()
        self.assertFalse(app.exception)
        profile_ids = list(app.session_state["farm_profiles"])
        self.assertEqual(len(profile_ids), 1)
        app.selectbox(key="farm_profile_selected").select(profile_ids[0]).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["farm_district"], "Indore")
        self.assertTrue(
            any("Insufficient data" in item.value for item in app.markdown)
            or any("Insufficient data" in item.value for item in app.caption)
        )

    def test_catalog_contains_the_four_requested_crops_and_is_pending(self):
        crops, weights = load_farm_planning_data()
        self.assertEqual(
            {crop["crop_name"] for crop in crops},
            {"Soybean", "Wheat", "Gram (Chana)", "Garlic", "Cotton", "Red Chilli"},
        )
        self.assertEqual(
            {crop["verification_status"] for crop in crops},
            {"DATA_PENDING", "OUTDATED"},
        )
        self.assertAlmostEqual(sum(weights.values()), 1)

    def test_missing_verified_agronomy_yields_insufficient_data_not_a_score(self):
        crops, weights = load_farm_planning_data()
        result = recommend_farm_crops(
            crops,
            weights=weights,
            district_id="indore",
            agro_climatic_zone_id="IX",
            soil_group="Medium Black Soil",
            soil_texture="Clay Loam",
            season="Kharif",
            area_hectares=1,
            irrigation_type="Rainfed",
            available_irrigation_water_mm=0,
        )
        soybean = next(item for item in result if item["crop_name"] == "Soybean")
        self.assertEqual(soybean["suitability_category"], "Insufficient data")
        self.assertIsNone(soybean["score_percent"])
        self.assertFalse(soybean["score_is_probability"])
        self.assertTrue(soybean["missing_information"])

    def test_incompatible_season_is_not_rescued_by_other_high_factors(self):
        crop = {
            "crop_id": "wheat",
            "crop_name": "Wheat",
            "seasons": ["Rabi"],
            "suitable_soil_groups": ["Medium Black Soil"],
            "suitable_soil_textures": ["Clay Loam"],
            "suitable_district_ids": ["indore"],
            "suitable_agro_climatic_zone_ids": ["IX"],
            "water_requirement_mm": 0,
            "suitable_irrigation_types": ["Canal"],
            "verification_status": "VERIFIED",
            "source_name": "Test fixture only",
        }
        result = recommend_farm_crops(
            [crop],
            weights={
                "soil_compatibility": 0.3,
                "season_compatibility": 0.2,
                "district_zone_compatibility": 0.15,
                "water_suitability": 0.2,
                "soil_ph_compatibility": 0.05,
                "weather_compatibility": 0.1,
            },
            district_id="indore",
            agro_climatic_zone_id="IX",
            soil_group="Medium Black Soil",
            soil_texture="Clay Loam",
            season="Kharif",
            area_hectares=1,
            irrigation_type="Canal",
            available_irrigation_water_mm=500,
        )
        self.assertEqual(result[0]["suitability_category"], "Incompatible season")
        self.assertIsNone(result[0]["score_percent"])

    def test_weighted_score_normalizes_unentered_optional_weather(self):
        crop = {
            "crop_id": "wheat",
            "crop_name": "Wheat",
            "seasons": ["Rabi"],
            "suitable_soil_groups": ["Medium Black Soil"],
            "suitable_soil_textures": ["Clay Loam"],
            "suitable_district_ids": ["indore"],
            "suitable_agro_climatic_zone_ids": ["IX"],
            "water_requirement_mm": 250,
            "suitable_irrigation_types": ["Canal"],
            "verification_status": "VERIFIED",
            "source_name": "Test fixture only",
        }
        result = recommend_farm_crops(
            [crop],
            weights={
                "soil_compatibility": 0.3,
                "season_compatibility": 0.2,
                "district_zone_compatibility": 0.15,
                "water_suitability": 0.2,
                "soil_ph_compatibility": 0.05,
                "weather_compatibility": 0.1,
            },
            district_id="indore",
            agro_climatic_zone_id="IX",
            soil_group="Medium Black Soil",
            soil_texture="Clay Loam",
            season="Rabi",
            area_hectares=1,
            irrigation_type="Canal",
            available_irrigation_water_mm=300,
        )
        self.assertEqual(result[0]["suitability_category"], "High suitability")
        self.assertEqual(result[0]["score_percent"], 100)
        self.assertEqual(result[0]["factors"]["weather_compatibility"], None)

    def test_water_assessment_does_not_mix_rainfall_with_irrigation_water(self):
        crop = {
            "crop_name": "Example crop",
            "water_requirement_mm": 300,
            "verification_status": "VERIFIED",
            "source_name": "Test fixture only",
        }
        result = assess_water_suitability(
            crop,
            area_hectares=2,
            irrigation_type="Canal",
            available_irrigation_water_mm=250,
        )
        self.assertEqual(result["status"], "Below configured requirement")
        self.assertEqual(result["difference_mm"], -50)
        self.assertEqual(result["difference_volume_m3"], -1000)
        pending = assess_water_suitability(
            {**crop, "verification_status": "DATA_PENDING"},
            area_hectares=2,
            irrigation_type="Rainfed",
            available_irrigation_water_mm=1000,
        )
        self.assertEqual(pending["status"], "Insufficient data")

    def test_nutrient_plan_requires_verified_rates_and_reports_nutrients_not_products(self):
        pending_crop, _ = load_farm_planning_data()
        pending = verified_nutrient_plan(pending_crop[0], area_hectares=0.40468564224)
        self.assertEqual(pending["status"], "No verified nutrient recommendation")
        verified = verified_nutrient_plan(
            {
                "crop_name": "Fixture crop",
                "verification_status": "VERIFIED",
                "source_name": "Test fixture only",
                "fertilizer_recommendations": {
                    "verification_status": "VERIFIED",
                    "nutrient_rates_kg_per_hectare": {"N": 10, "P2O5": 20, "K2O": 30},
                },
            },
            area_hectares=0.40468564224,
        )
        self.assertAlmostEqual(verified["area_acres"], 1, places=6)
        self.assertAlmostEqual(verified["nutrients"]["N"]["rate_kg_per_acre"], 4.0468564224)
        self.assertAlmostEqual(verified["nutrients"]["N"]["total_kg_for_farm"], 4.0468564224)
        self.assertFalse(verified["is_product_quantity"])

    def test_calendar_filters_season_and_keeps_unverified_dates_explicit(self):
        records = load_crop_calendar()
        rabi = get_crop_calendar_entries(records, season="Rabi", district_id="indore")
        self.assertEqual({item["crop_id"] for item in rabi}, {"wheat", "gram", "garlic"})
        self.assertTrue(all(item["calendar_label"] == "Dates pending verification" for item in rabi))
        kharif = get_crop_calendar_entries(records, season="Kharif")
        self.assertEqual({item["crop_id"] for item in kharif}, {"soybean", "cotton", "red-chilli"})
        cotton = next(item for item in kharif if item["crop_id"] == "cotton")
        self.assertEqual(cotton["calendar_label"], "Historical source; review needed")
        self.assertEqual(cotton["sowing_window_text"], "Second fortnight of June")
        zaid = get_crop_calendar_entries(records, season="Zaid")
        self.assertEqual(zaid, [])

    def test_profit_scenarios_and_break_even_use_acres_and_quintals(self):
        result = calculate_profit_scenarios(
            area_acres=2,
            yield_quintals_per_acre=10,
            price_inr_per_quintal=3000,
            total_cost=40000,
        )
        self.assertEqual(result["cost_per_acre"], 20000)
        self.assertEqual(result["break_even_price_inr_per_quintal"], 2000)
        self.assertEqual(result["scenarios"]["Normal"]["production_quintals"], 20)
        self.assertEqual(result["scenarios"]["Normal"]["revenue"], 60000)
        self.assertEqual(result["scenarios"]["Normal"]["profit"], 20000)

    def test_save_farm_profile_supports_create_and_update_with_timestamps(self):
        profile = {
            "district": "Indore",
            "village": "Example",
            "soil_group": "Medium Black Soil",
            "soil_texture": "Clay Loam",
            "soil_ph": 7.1,
            "soil_moisture_pct": None,
            "data_source": "Laboratory Test",
            "measurement_notes": "Example source",
            "area_hectares": 0.40468564224,
            "land_unit": "Acre",
            "available_irrigation_water_mm": 100,
            "irrigation_type": "Open Well",
            "season": "Rabi",
            "soil_test_date": "2026-12-01",
        }
        saved, profile_id = save_farm_profile({}, profile=profile)
        self.assertTrue(profile_id)
        self.assertIn("created_at", saved[profile_id])
        self.assertEqual(saved[profile_id]["area_hectares"], 0.40468564224)
        updated, same_id = save_farm_profile(saved, profile={**profile, "village": "Updated"}, profile_id=profile_id)
        self.assertEqual(same_id, profile_id)
        self.assertEqual(updated[profile_id]["created_at"], saved[profile_id]["created_at"])
        self.assertEqual(updated[profile_id]["village"], "Updated")

    def test_farm_profile_store_persists_across_store_instances(self):
        directory = tempfile.mkdtemp()
        try:
            db_path = Path(directory) / "profiles.sqlite3"
            store = FarmProfileStore(db_path)
            profile = {
                "profile_id": "profile-1",
                "district": "Indore",
                "district_id": "indore",
                "village": "Example",
                "block": "Example block",
                "soil_group": "Medium Black Soil",
                "soil_texture": "Clay Loam",
                "data_source": "Laboratory Test",
                "area_hectares": 0.40468564224,
                "area_value": 1.0,
                "land_unit": "Acre",
                "season": "Rabi",
                "irrigation_type": "Borewell",
                "created_at": "2027-01-01T00:00:00Z",
                "updated_at": "2027-01-01T00:00:00Z",
            }
            store.upsert_profile(profile)
            reloaded = FarmProfileStore(db_path).list_profiles()
            self.assertEqual(reloaded["profile-1"]["district"], "Indore")
            self.assertEqual(reloaded["profile-1"]["block"], "Example block")
        finally:
            gc.collect()
            shutil.rmtree(directory, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
