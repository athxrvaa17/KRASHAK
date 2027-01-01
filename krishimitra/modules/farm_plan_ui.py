from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pandas as pd
import streamlit as st

from krishimitra.modules.agronomy import SOIL_DATA_SOURCES, SOIL_GROUPS, SOIL_TEXTURES
from krishimitra.modules.crop_calendar import get_crop_calendar_entries, load_crop_calendar
from krishimitra.modules.district_service import find_mp_district, load_mp_district_catalog
from krishimitra.modules.farm_profile_store import FarmProfileStore
from krishimitra.modules.farm_reports import build_simple_pdf, farm_plan_report_lines
from krishimitra.modules.farm_planning import (
    IRRIGATION_TYPES,
    assess_water_suitability,
    calculate_profit_scenarios,
    load_farm_planning_data,
    recommend_farm_crops,
    save_farm_profile,
    verified_nutrient_plan,
)


CURRENT_PROFILE = "Current inputs"


def _load_selected_profile() -> None:
    profile_id = st.session_state.get("farm_profile_selected")
    profile = st.session_state.get("farm_profiles", {}).get(profile_id)
    if profile is None:
        st.session_state["farm_active_profile_id"] = None
        return
    st.session_state["farm_active_profile_id"] = profile_id
    values = {
        "farm_name": profile.get("name", ""),
        "farm_block": profile.get("block", ""),
        "farm_district": profile.get("district", "Select district"),
        "farm_village": profile.get("village", ""),
        "farm_latitude": profile.get("latitude"),
        "farm_longitude": profile.get("longitude"),
        "farm_soil_group": profile.get("soil_group", "Other / Unknown"),
        "farm_soil_texture": profile.get("soil_texture", "Other / Unknown"),
        "farm_soil_ph": profile.get("soil_ph"),
        "farm_soil_moisture_pct": profile.get("soil_moisture_pct"),
        "farm_soil_depth_cm": profile.get("soil_depth_cm"),
        "farm_soil_organic_carbon_pct": profile.get("organic_carbon_pct"),
        "farm_soil_n_status": profile.get("nitrogen_status") or "Unknown",
        "farm_soil_p_status": profile.get("phosphorus_status") or "Unknown",
        "farm_soil_k_status": profile.get("potassium_status") or "Unknown",
        "farm_soil_ec": profile.get("electrical_conductivity_ds_m"),
        "farm_soil_test_date": profile.get("soil_test_date") or "",
        "farm_soil_data_source": profile.get("data_source", "Unknown"),
        "farm_measurement_notes": profile.get("measurement_notes", ""),
        "farm_area_unit": profile.get("land_unit", "Acre"),
        "farm_area_value": profile.get("area_value", 2.0),
        "farm_area_district": profile.get("district", ""),
        "farm_area_village": profile.get("village", ""),
        "farm_area_hectares_per_local_unit": profile.get("hectares_per_local_unit", 0.0),
        "farm_area_verification_source": profile.get("area_conversion_source", ""),
        "farm_area_verified": bool(profile.get("area_conversion_verified", False)),
        "farm_water": profile.get("available_irrigation_water_mm") or 0.0,
        "farm_irrigation_type": profile.get("irrigation_type", "Rainfed"),
        "farm_season": profile.get("season", "Rabi"),
        "farm_forecast_rainfall_mm": profile.get("weather_rainfall_mm"),
        "farm_forecast_temperature_c": profile.get("weather_temperature_c"),
        "farm_include_weather": profile.get("weather_rainfall_mm") is not None
        or profile.get("weather_temperature_c") is not None,
    }
    for key, value in values.items():
        st.session_state[key] = value


def _source_caption(record: dict[str, Any]) -> str:
    source = record.get("source_name") or "No source recorded"
    year = record.get("source_year")
    return f"{source}{f' · {year}' if year else ''} · {record.get('verification_status', 'DATA_PENDING')}"


def render_farm_plan(*, area_input: Callable[..., float | None]) -> None:
    st.caption(
        "Transparent rule-based planning for Madhya Pradesh. "
        "Missing or unverified crop data is shown as a gap, not an agronomic recommendation."
    )
    try:
        catalogs = load_mp_district_catalog()
        crop_records, weights = load_farm_planning_data()
        calendar_records = load_crop_calendar()
    except ValueError as error:
        st.error(f"Farm planning data could not be loaded: {error}")
        return

    saved_notice = st.session_state.pop("farm_profile_saved_notice", None)
    if saved_notice:
        st.success(saved_notice)

    districts = catalogs["district_catalog"]["districts"]
    district_names = [record["district_name"] for record in districts]
    district_options = ["Select district", *district_names]
    if st.session_state.get("farm_district") not in district_options:
        st.session_state["farm_district"] = "Select district"

    saved_profiles = st.session_state.get("farm_profiles", {})
    profile_ids = [CURRENT_PROFILE, *saved_profiles]

    def profile_label(profile_id: str) -> str:
        if profile_id == CURRENT_PROFILE:
            return CURRENT_PROFILE
        profile = saved_profiles[profile_id]
        return f"{profile.get('name') or profile.get('district', 'Farm')} · {profile_id[:8]}"

    st.selectbox(
        "Load a saved farm",
        profile_ids,
        key="farm_profile_selected",
        format_func=profile_label,
        on_change=_load_selected_profile,
        help="Profiles are stored permanently in the local SQLite database.",
    )

    with st.form("farm_plan_profile_form", clear_on_submit=False):
        left, right = st.columns(2)
        with left:
            st.text_input("Farm or plot name", key="farm_name")
            st.selectbox("District", district_options, key="farm_district")
            st.text_input("Block / tehsil (optional)", key="farm_block")
            st.text_input("Village (optional)", key="farm_village")
            latitude = st.number_input(
                "Latitude (optional)", min_value=-90.0, max_value=90.0,
                value=st.session_state.get("farm_latitude"),
                key="farm_latitude",
            )
            longitude = st.number_input(
                "Longitude (optional)", min_value=-180.0, max_value=180.0,
                value=st.session_state.get("farm_longitude"),
                key="farm_longitude",
            )
        with right:
            area_hectares = area_input("Farm area", key_prefix="farm_area", default_value=2.0)
            st.selectbox("Growing season", ["Kharif", "Rabi", "Zaid"], key="farm_season")
            st.selectbox("Irrigation type", IRRIGATION_TYPES, key="farm_irrigation_type")
            st.number_input(
                "Seasonal irrigation water available (mm)",
                min_value=0.0, max_value=2000.0, step=25.0, key="farm_water",
                help="Irrigation-water estimate only. Separate from rainfall and soil moisture.",
            )

        st.subheader("Soil profile")
        soil_left, soil_right = st.columns(2)
        with soil_left:
            st.selectbox("Soil group", SOIL_GROUPS, key="farm_soil_group")
            st.selectbox("Soil texture", SOIL_TEXTURES, key="farm_soil_texture")
            st.number_input(
                "Measured soil pH (optional)", min_value=0.0, max_value=14.0,
                value=None, step=0.1, key="farm_soil_ph",
            )
            st.number_input(
                "Measured soil moisture (%) (optional)", min_value=0.0, max_value=100.0,
                value=None, step=1.0, key="farm_soil_moisture_pct",
            )
            st.number_input(
                "Soil depth (cm, optional)", min_value=0.0,
                value=None, step=5.0, key="farm_soil_depth_cm",
            )
            st.number_input(
                "Organic carbon (%) (optional)", min_value=0.0, max_value=100.0,
                value=None, step=0.1, key="farm_soil_organic_carbon_pct",
            )
        with soil_right:
            st.text_input("Nitrogen status (optional)", key="farm_soil_n_status")
            st.text_input("Phosphorus status (optional)", key="farm_soil_p_status")
            st.text_input("Potassium status (optional)", key="farm_soil_k_status")
            st.number_input(
                "Electrical conductivity (dS/m, optional)", min_value=0.0,
                value=None, step=0.1, key="farm_soil_ec",
            )
            st.text_input(
                "Soil test date (YYYY-MM-DD, optional)", key="farm_soil_test_date"
            )
            st.selectbox("Soil data source", SOIL_DATA_SOURCES, key="farm_soil_data_source")

        st.text_area("Measurement notes", key="farm_measurement_notes", height=80)
        card = st.file_uploader(
            "Attach a Soil Health Card or test report",
            type=["pdf", "jpg", "jpeg", "png"],
            key="farm_soil_card",
        )
        if card:
            st.caption(
                "The file name is retained for reference. This interface does not extract "
                "or verify laboratory values from uploads."
            )

        include_weather = st.checkbox(
            "Include a user-entered weather scenario",
            key="farm_include_weather",
        )
        rainfall = None
        temperature = None
        if include_weather:
            rainfall = st.number_input(
                "Rainfall scenario (mm, optional)", min_value=0.0,
                value=None, step=5.0, key="farm_forecast_rainfall_mm",
            )
            temperature = st.number_input(
                "Mean temperature scenario (C, optional)", min_value=-20.0,
                max_value=60.0, value=None, step=1.0, key="farm_forecast_temperature_c",
            )
            st.info("User-entered weather scenario; no weather feed is connected.")

        save_submitted = st.form_submit_button(
            "Save farm profile",
            key="save_farm_profile",
            icon=":material/save:",
            type="primary",
        )

    if save_submitted:
        district_record = find_mp_district(st.session_state.farm_district, catalogs)
        if area_hectares is None:
            st.error("Enter a valid farm area before saving.")
        elif district_record is None:
            st.error("Select a valid Madhya Pradesh district before saving.")
        else:
            profile = {
                "name": st.session_state.get("farm_name", ""),
                "district": district_record["district_name"],
                "district_id": district_record["district_id"],
                "block": st.session_state.get("farm_block", ""),
                "village": st.session_state.get("farm_village", ""),
                "latitude": st.session_state.get("farm_latitude"),
                "longitude": st.session_state.get("farm_longitude"),
                "agro_climatic_zone_id": district_record.get("agro_climatic_zone_id"),
                "soil_group": st.session_state.farm_soil_group,
                "soil_texture": st.session_state.farm_soil_texture,
                "soil_depth_cm": st.session_state.get("farm_soil_depth_cm"),
                "soil_ph": st.session_state.get("farm_soil_ph"),
                "soil_moisture_pct": st.session_state.get("farm_soil_moisture_pct"),
                "organic_carbon_pct": st.session_state.get("farm_soil_organic_carbon_pct"),
                "nitrogen_status": st.session_state.farm_soil_n_status,
                "phosphorus_status": st.session_state.farm_soil_p_status,
                "potassium_status": st.session_state.farm_soil_k_status,
                "electrical_conductivity_ds_m": st.session_state.get("farm_soil_ec"),
                "soil_test_date": st.session_state.farm_soil_test_date or None,
                "data_source": st.session_state.farm_soil_data_source,
                "measurement_notes": st.session_state.farm_measurement_notes,
                "soil_health_card_filename": card.name if card else None,
                "area_hectares": area_hectares,
                "area_value": st.session_state.farm_area_value,
                "land_unit": st.session_state.farm_area_unit,
                "hectares_per_local_unit": st.session_state.get("farm_area_hectares_per_local_unit", 0.0),
                "area_conversion_source": st.session_state.get("farm_area_verification_source", ""),
                "area_conversion_verified": bool(st.session_state.get("farm_area_verified", False)),
                "available_irrigation_water_mm": st.session_state.farm_water,
                "irrigation_type": st.session_state.farm_irrigation_type,
                "season": st.session_state.farm_season,
                "weather_rainfall_mm": rainfall,
                "weather_temperature_c": temperature,
                "provenance": "User-entered; not independently verified.",
            }
            try:
                updated, profile_id = save_farm_profile(
                    saved_profiles,
                    profile=profile,
                    profile_id=st.session_state.get("farm_active_profile_id"),
                )
                FarmProfileStore().upsert_profile(updated[profile_id])
                st.session_state.farm_profiles = updated
                st.session_state.farm_active_profile_id = profile_id
                st.session_state["farm_profile_saved_notice"] = (
                    f"Farm profile saved permanently ({profile_id[:8]})."
                )
                st.rerun()
            except ValueError as error:
                st.error(str(error))
            except Exception as error:
                st.error(f"Could not save the profile locally: {error}")

    active_profile_id = st.session_state.get("farm_active_profile_id")
    if active_profile_id:
        if st.checkbox("Confirm permanent profile deletion", key="farm_confirm_delete"):
            if st.button("Delete active farm profile", key="delete_farm_profile", type="secondary"):
                try:
                    FarmProfileStore().delete_profile(active_profile_id)
                    updated = dict(saved_profiles)
                    updated.pop(active_profile_id, None)
                    st.session_state.farm_profiles = updated
                    st.session_state.farm_active_profile_id = None
                    st.session_state.farm_profile_selected = CURRENT_PROFILE
                    st.success("Farm profile deleted.")
                    st.rerun()
                except Exception as error:
                    st.error(f"Could not delete the profile: {error}")

    district_record = find_mp_district(st.session_state.farm_district, catalogs)
    if district_record is None or area_hectares is None:
        st.info("Choose a district and valid farm area to view planning results.")
        return

    zone_id = district_record.get("agro_climatic_zone_id")
    season = st.session_state.farm_season
    season_crops = [
        crop for crop in crop_records
        if season.casefold() in {str(value).casefold() for value in crop.get("seasons", [])}
    ]
    try:
        recommendations = recommend_farm_crops(
            season_crops,
            weights=weights,
            district_id=district_record["district_id"],
            agro_climatic_zone_id=zone_id,
            soil_group=st.session_state.farm_soil_group,
            soil_texture=st.session_state.farm_soil_texture,
            season=season,
            area_hectares=area_hectares,
            irrigation_type=st.session_state.farm_irrigation_type,
            available_irrigation_water_mm=st.session_state.farm_water,
            soil_ph=st.session_state.get("farm_soil_ph"),
            soil_moisture_pct=st.session_state.get("farm_soil_moisture_pct"),
            rainfall_forecast_mm=rainfall,
            mean_temperature_forecast_c=temperature,
        )
    except ValueError as error:
        st.error(f"Farm plan inputs need attention: {error}")
        return

    overview, soil, advisor, planner, profit, reports = st.tabs(
        [
            ":material/dashboard: Overview",
            ":material/soil_alt: Soil Profile",
            ":material/eco: Crop Advisor",
            ":material/plan: Crop Planner",
            ":material/payments: Profit Simulator",
            ":material/article: Reports",
        ]
    )

    with overview:
        cols = st.columns(4)
        cols[0].metric("Farm area", f"{area_hectares / 0.40468564224:.2f} acres", border=True)
        cols[1].metric("District", district_record["district_name"], border=True)
        cols[2].metric("Season", season, border=True)
        cols[3].metric(
            "Top crop candidates",
            str(len(recommendations[:3])) if recommendations else "0",
            border=True,
        )
        st.caption("Soil, water, crop, NPK and profit status are shown only when configured data is available.")
        if recommendations:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Crop": item["crop_name"],
                        "Status": item["suitability_category"],
                        "Score": (
                            f"{item['score_percent']:.1f}/100"
                            if item["score_percent"] is not None else "Unavailable"
                        ),
                    }
                    for item in recommendations[:3]
                ]),
                width="stretch",
                hide_index=True,
                alt="Top crop candidates with explicit data availability status",
            )

    with soil:
        st.info(
            "A district soil baseline and a farmer Soil Health Card/lab test are different data sources.",
            icon=":material/info:",
        )
        st.dataframe(
            pd.DataFrame([{
                "District": district_record["district_name"],
                "Block / Tehsil": st.session_state.farm_block or "Not supplied",
                "Village": st.session_state.farm_village or "Not supplied",
                "Soil group": st.session_state.farm_soil_group,
                "Soil texture": st.session_state.farm_soil_texture,
                "pH": st.session_state.get("farm_soil_ph") or "Not supplied",
                "Organic carbon (%)": st.session_state.get("farm_soil_organic_carbon_pct") or "Not supplied",
                "Data source": st.session_state.farm_soil_data_source,
                "Test date": st.session_state.farm_soil_test_date or "Not supplied",
            }]),
            width="stretch",
            hide_index=True,
            alt="Farm-specific soil profile and source status",
        )
        st.caption("Regional maps and laboratory measurements must not be overwritten into one another.")

    with advisor:
        if not recommendations:
            st.info(f"No crops are configured for {season}.")
        for crop in recommendations[:3]:
            with st.container(border=True):
                st.markdown(f"**{crop['crop_name']}** · {crop['suitability_category']}")
                if crop["score_percent"] is not None:
                    st.caption(f"Suitability score: {crop['score_percent']:.1f}/100 · not a probability.")
                if crop["reasons"]:
                    st.write("**Supporting factors:** " + " · ".join(crop["reasons"]))
                if crop["limiting_factors"]:
                    st.write("**Limitations:** " + " · ".join(crop["limiting_factors"]))
                if crop["missing_information"]:
                    st.write("**Still needed:** " + " · ".join(crop["missing_information"]))
                st.caption(_source_caption(crop))

    with planner:
        st.subheader("Water assessment")
        water_rows = []
        for crop in recommendations[:3]:
            record = next(item for item in crop_records if item["crop_id"] == crop["crop_id"])
            assessment = assess_water_suitability(
                record,
                area_hectares=area_hectares,
                irrigation_type=st.session_state.farm_irrigation_type,
                available_irrigation_water_mm=st.session_state.farm_water,
            )
            water_rows.append({
                "Crop": crop["crop_name"],
                "Available irrigation water (mm)": assessment["available_irrigation_water_mm"],
                "Verified crop requirement (mm)": assessment["crop_water_requirement_mm"],
                "Status": assessment["status"],
                "Source status": assessment["verification_status"],
            })
        if water_rows:
            st.dataframe(
                pd.DataFrame(water_rows),
                width="stretch",
                hide_index=True,
                alt="Water availability compared with verified crop requirements",
            )

        st.subheader("Nutrient planner")
        crop_by_name = {item["crop_name"]: item for item in crop_records}
        selected_crop = st.selectbox(
            "Crop for nutrient estimate", list(crop_by_name), key="farm_nutrient_crop"
        )
        nutrient_plan = verified_nutrient_plan(crop_by_name[selected_crop], area_hectares=area_hectares)
        if nutrient_plan["nutrients"]:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Nutrient": nutrient,
                        "kg/hectare": values["rate_kg_per_hectare"],
                        "kg/acre": values["rate_kg_per_acre"],
                        "Total kg for farm": values["total_kg_for_farm"],
                    }
                    for nutrient, values in nutrient_plan["nutrients"].items()
                ]),
                width="stretch",
                hide_index=True,
                alt=f"Verified nutrient rates for {selected_crop}",
            )
        else:
            st.info("Verified fertilizer recommendation is currently unavailable for this crop/location.")
        st.caption("Nutrient mass is not commercial fertilizer-product mass.")

        st.subheader("Seasonal crop calendar")
        calendar_rows = get_crop_calendar_entries(
            calendar_records,
            season=season,
            district_id=district_record["district_id"],
            agro_climatic_zone_id=zone_id,
        )
        if not calendar_rows:
            st.info(f"No crop-season entries are configured for {season}.")
        else:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Crop": next(
                            (item["crop_name"] for item in crop_records if item["crop_id"] == row["crop_id"]),
                            row["crop_id"],
                        ),
                        "Season": row["season"],
                        "Sowing": row.get("sowing_window_text")
                        or ("Not verified" if not row["sowing_start"] else row["sowing_start"]),
                        "Harvest": "Not verified" if not row["harvest_start"] else row["harvest_start"],
                        "Status": row["calendar_label"],
                    }
                    for row in calendar_rows
                ]),
                width="stretch",
                hide_index=True,
                alt=f"{season} crop calendar with verification status",
            )

    with profit:
        st.caption("All profit values are user-entered scenarios, not guaranteed outcomes.")
        area_acres = area_hectares / 0.40468564224
        cost_inputs = st.columns(2)
        seed = cost_inputs[0].number_input("Seed cost (₹)", min_value=0.0, value=0.0, key="fp_seed_cost")
        fertilizer = cost_inputs[1].number_input("Fertilizer cost (₹)", min_value=0.0, value=0.0, key="fp_fertilizer_cost")
        pesticide = cost_inputs[0].number_input("Pesticide cost (₹)", min_value=0.0, value=0.0, key="fp_pesticide_cost")
        labour = cost_inputs[1].number_input("Labour cost (₹)", min_value=0.0, value=0.0, key="fp_labour_cost")
        machinery = cost_inputs[0].number_input("Machinery cost (₹)", min_value=0.0, value=0.0, key="fp_machinery_cost")
        diesel = cost_inputs[1].number_input("Diesel cost (₹)", min_value=0.0, value=0.0, key="fp_diesel_cost")
        irrigation = cost_inputs[0].number_input("Irrigation cost (₹)", min_value=0.0, value=0.0, key="fp_irrigation_cost")
        other = cost_inputs[1].number_input("Other cost (₹)", min_value=0.0, value=0.0, key="fp_other_cost")
        yield_quintals = st.number_input(
            "Expected yield (quintal/acre)", min_value=0.1, value=10.0, key="fp_yield"
        )
        price = st.number_input(
            "Expected selling price (₹/quintal)", min_value=0.1, value=2500.0, key="fp_price"
        )
        total_cost = seed + fertilizer + pesticide + labour + machinery + diesel + irrigation + other
        try:
            result = calculate_profit_scenarios(
                area_acres=area_acres,
                yield_quintals_per_acre=yield_quintals,
                price_inr_per_quintal=price,
                total_cost=total_cost,
            )
            cols = st.columns(3)
            cols[0].metric("Cost / acre", f"₹{result['cost_per_acre']:,.0f}", border=True)
            cols[1].metric(
                "Break-even price",
                f"₹{result['break_even_price_inr_per_quintal']:,.0f}/quintal",
                border=True,
            )
            normal = result["scenarios"]["Normal"]
            cols[2].metric(
                "Normal scenario profit",
                f"₹{normal['profit']:,.0f}",
                border=True,
            )
            st.dataframe(
                pd.DataFrame([
                    {
                        "Scenario": name,
                        "Production (quintal)": values["production_quintals"],
                        "Price (₹/quintal)": values["selling_price_inr_per_quintal"],
                        "Revenue (₹)": values["revenue"],
                        "Profit/Loss (₹)": values["profit"],
                    }
                    for name, values in result["scenarios"].items()
                ]),
                width="stretch",
                hide_index=True,
                alt="Low, normal and best crop profit scenarios from manual assumptions",
            )
        except ValueError as error:
            st.error(str(error))

    with reports:
        st.info(
            "Reports include only verified status labels and user-entered values. "
            "No soil-test extraction or financial guarantee is inferred.",
        )
        report_profile = {
            "district": district_record["district_name"],
            "block": st.session_state.farm_block,
            "village": st.session_state.farm_village,
            "area_acres": area_hectares / 0.40468564224,
            "season": season,
            "soil_group": st.session_state.farm_soil_group,
            "soil_texture": st.session_state.farm_soil_texture,
            "data_source": st.session_state.farm_soil_data_source,
            "soil_test_date": st.session_state.farm_soil_test_date,
        }
        lines = farm_plan_report_lines(
            report_profile,
            ["Recommendation data: source-backed or pending; no values are inferred."],
        )
        pdf = build_simple_pdf("KRASHAK Farm Plan Report", lines)
        st.download_button(
            "Download Farm Plan report (PDF)",
            data=pdf,
            file_name="krashak_farm_plan.pdf",
            mime="application/pdf",
            icon=":material/download:",
            width="stretch",
        )
        st.dataframe(
            pd.DataFrame({"Source registry": [
                "District directory: PARTIALLY_VERIFIED",
                "Agro-climatic mapping: PARTIALLY_VERIFIED",
                "Four requested crops: DATA_PENDING",
                "Cotton/Red Chilli: OUTDATED",
                "Soil Health Card upload: FILE NAME ONLY, values not extracted",
            ]}),
            width="stretch",
            hide_index=True,
            alt="Agricultural source and verification status registry",
        )
