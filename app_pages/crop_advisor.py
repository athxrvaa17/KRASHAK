from __future__ import annotations

import streamlit as st

from app import render_health_tab
from krishimitra.modules.district_service import find_mp_district, load_mp_district_catalog
from krishimitra.modules.farm_planning import load_farm_planning_data, recommend_farm_crops
from krishimitra.ui.components import render_page_header


render_page_header(
    "Crop advisor",
    "Rule-based crop fit from the current catalog. Scores are withheld when verified agronomy data is missing.",
    icon=":material/eco:",
)
profiles = st.session_state.get("farm_profiles", {})
if not profiles:
    st.info("Save a farm profile in Farm plan to personalize crop advice.")
    st.page_link("app_pages/farm_plan.py", label="Open farm plan", icon=":material/arrow_forward:")
else:
    profile_id = st.selectbox(
        "Farm profile", list(profiles),
        format_func=lambda key: f"{profiles[key].get('district', 'Farm')} · {key[:8]}",
        key="advisor_profile_id",
    )
    profile = profiles[profile_id]
    crop_records, weights = load_farm_planning_data()
    district_catalog = load_mp_district_catalog()
    district = find_mp_district(profile.get("district", ""), district_catalog)
    if district is None:
        st.warning("The saved profile district is not in the current district catalog.")
    else:
        season = profile.get("season", "Rabi")
        zone_id = district.get("agro_climatic_zone_id") if district.get("verification_status") == "VERIFIED" else None
        candidates = [
            crop for crop in crop_records
            if season.casefold() in {str(value).casefold() for value in crop.get("seasons", [])}
        ]
        recommendations = recommend_farm_crops(
            candidates,
            weights=weights,
            district_id=district["district_id"],
            agro_climatic_zone_id=zone_id,
            soil_group=profile.get("soil_group"),
            soil_texture=profile.get("soil_texture"),
            season=season,
            area_hectares=float(profile.get("area_hectares", 0)),
            irrigation_type=profile.get("irrigation_type", "Rainfed"),
            available_irrigation_water_mm=profile.get("available_irrigation_water_mm"),
            soil_ph=profile.get("soil_ph"),
            soil_moisture_pct=profile.get("soil_moisture_pct"),
            rainfall_forecast_mm=profile.get("weather_rainfall_mm"),
            mean_temperature_forecast_c=profile.get("weather_temperature_c"),
        )
        if not recommendations:
            st.info(f"No crops are configured for {season}.")
        for crop in recommendations[:3]:
            with st.container(border=True):
                st.markdown(f"**{crop['crop_name']}** · {crop['suitability_category']}")
                if crop["score_percent"] is not None:
                    st.metric("Suitability score · not probability", f"{crop['score_percent']:.1f}/100")
                if crop["reasons"]:
                    st.write("**Supporting factors:** " + " · ".join(crop["reasons"]))
                if crop["limiting_factors"]:
                    st.write("**Limitations:** " + " · ".join(crop["limiting_factors"]))
                if crop["missing_information"]:
                    st.write("**Still needed:** " + " · ".join(crop["missing_information"]))
                st.caption(f"{crop['verification_status']} · {crop['source_name'] or 'No source recorded'}")

if st.toggle("Open crop-health observation guide", key="advisor_show_crop_health"):
    render_health_tab()
