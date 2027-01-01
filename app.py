from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
import sqlite3

from krishimitra.modules.agronomy import (
    AGRONOMY_SAMPLE_PROVENANCE,
    SOIL_DATA_SOURCES,
    SOIL_GROUPS,
    SOIL_TEXTURES,
    input_cost_breakdown,
    nutrient_requirements,
    save_district_soil_profile,
)
from krishimitra.modules.crop_calendar import (
    get_crop_calendar_entries,
    load_crop_calendar,
)
from krishimitra.modules.crop_recommendation import estimate_profit, recommend_crops
from krishimitra.modules.crop_health import get_guidance
from krishimitra.modules.district_service import find_mp_district, load_mp_district_catalog
from krishimitra.modules.farm_planning import (
    IRRIGATION_TYPES,
    assess_water_suitability,
    load_farm_planning_data,
    recommend_farm_crops,
    save_farm_profile,
    verified_nutrient_plan,
)
from krishimitra.modules.farm_plan_ui import render_farm_plan
from krishimitra.modules.finance import summarize_finances
from krishimitra.modules.mandi import latest_price
from krishimitra.modules.dharun_mandi_client import DharunAPIError
from krishimitra.modules.market_service import (
    MarketCacheError,
    MarketSettings,
    compare_mandi_price_with_msp,
    discover_dharun_commodities,
    get_available_crops_by_district,
    get_market_snapshot,
    latest_market_quote,
    load_market_config,
    refresh_market_prices,
)
from krishimitra.modules.market_normalizer import canonical_crop, market_crop_name
from krishimitra.modules.msp import load_msp_records
from krishimitra.modules.machinery import filter_machinery
from krishimitra.modules.regional import (
    HINDI_AGRICULTURAL_TERMS,
    empty_mp_district_configuration,
    format_indian_date,
    format_indian_number,
    format_inr,
    set_mp_district_configuration,
)
from krishimitra.modules.sell_or_store import compare_sell_or_store
from krishimitra.modules.storage import search_storage
from krishimitra.modules.units import (
    AREA_UNITS,
    DISTANCE_UNITS,
    FERTILIZER_UNITS,
    WEIGHT_UNITS,
    WATER_UNITS,
    LocalAreaConversion,
    area_to_hectares,
    convert_distance,
    convert_fertilizer_rate,
    convert_water_volume,
    convert_weight,
    irrigation_requirement,
)
from krishimitra.modules.farm_profile_store import FarmProfileStore


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "sample"
ALL_AVAILABLE_CROPS = "All available crops"


def _reset_mandi_crop_selection() -> None:
    """Clear the crop widget whenever its district parent changes."""
    st.session_state["mandi_crop"] = None


def _mandi_crop_selection_for_options(
    current_crop: str | None, available_crops: list[str]
) -> str | None:
    """Keep a still-valid choice or fall back to the district's available set."""
    options = {ALL_AVAILABLE_CROPS, *available_crops}
    if current_crop in options:
        return current_crop
    return ALL_AVAILABLE_CROPS if available_crops else None


@st.cache_data
def read_csv(name: str) -> pd.DataFrame:
    return pd.read_csv(DATA / name)


def _init_state() -> None:
    defaults = {
        "farm_area_value": 2.0,
        "farm_area_unit": "Acre",
        "farm_soil": "Loamy",
        "farm_season": "Rabi",
        "farm_water": 450,
        "farm_district": "",
        "farm_profiles": {},
        "farm_profile_selected": "Current inputs",
        "farm_active_profile_id": None,
        "farm_soil_group": "Other / Unknown",
        "farm_soil_texture": "Other / Unknown",
        "farm_soil_data_source": "Unknown",
        "farm_irrigation_type": "Rainfed",
        "farm_village": "",
        "farm_name": "",
        "farm_block": "",
        "farm_latitude": None,
        "farm_longitude": None,
        "farm_measurement_notes": "",
        "finance_rows": None,
        "mp_district_config": empty_mp_district_configuration(),
        "district_soil_profiles": {},
        "farm_saved_soil_profile": "Current inputs",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value
    try:
        store = FarmProfileStore()
        stored_profiles = store.list_profiles()
        if stored_profiles:
            st.session_state.farm_profiles = {
                **stored_profiles,
                **st.session_state.farm_profiles,
            }
    except (OSError, sqlite3.Error) as error:
        st.warning(f"Persistent farm profile storage is unavailable: {error}")
    if not st.session_state.farm_profiles and st.session_state.district_soil_profiles:
        # One-session compatibility migration from the original district-keyed profile shape.
        migrated = {}
        for district, old_profile in st.session_state.district_soil_profiles.items():
            old_texture = old_profile.get("soil_type", "Other / Unknown")
            texture = old_texture if old_texture in SOIL_TEXTURES else "Other / Unknown"
            profile_id = f"legacy-{district.casefold().replace(' ', '-')}"
            migrated[profile_id] = {
                "profile_id": profile_id,
                "district": old_profile.get("district", district),
                "district_id": None,
                "village": "",
                "agro_climatic_zone_id": None,
                "soil_group": "Other / Unknown",
                "soil_texture": texture,
                "soil_depth_cm": None,
                "soil_ph": old_profile.get("soil_ph"),
                "soil_moisture_pct": old_profile.get("soil_moisture_pct"),
                "organic_carbon_pct": None,
                "nitrogen_status": None,
                "phosphorus_status": None,
                "potassium_status": None,
                "electrical_conductivity_ds_m": None,
                "soil_test_date": None,
                "data_source": "Unknown",
                "measurement_notes": old_profile.get("source_notes", ""),
                "area_hectares": 2 * 0.40468564224,
                "area_value": 2.0,
                "land_unit": "Acre",
                "hectares_per_local_unit": 0.0,
                "area_conversion_source": "",
                "area_conversion_verified": False,
                "available_irrigation_water_mm": 450.0,
                "irrigation_type": "Rainfed",
                "season": "Rabi",
                "farmer_id": None,
                "provenance": old_profile.get("provenance"),
            }
        st.session_state.farm_profiles = migrated
    if st.session_state.finance_rows is None:
        st.session_state.finance_rows = read_csv("finance_transactions.csv").to_dict("records")


def _market_settings() -> MarketSettings:
    try:
        secrets = st.secrets.to_dict()
    except FileNotFoundError:
        secrets = {}
    return MarketSettings.from_sources(secrets=secrets)


def _empty_market_snapshot(message: str) -> dict:
    return {
        "records": [],
        "source": None,
        "fetched_at": None,
        "status": "NOT_CHECKED",
        "availability_status": "NOT_CHECKED",
        "api_connection_result": None,
        "diagnostics": {},
        "no_data_reason": None,
        "freshness": "UNAVAILABLE",
        "stale": False,
        "error": message,
        "cache_ttl_seconds": 0,
        "stale_threshold_hours": 0,
        "last_successful_sync_at": None,
        "last_failed_sync_attempt": None,
    }


def _market_status_message(status: str) -> str:
    return {
        "API_CONNECTED_DATA_AVAILABLE": (
            "Dharun is connected and returned valid configured-crop records for the latest day."
        ),
        "API_CONNECTED_NO_MATCHING_DATA": (
            "Dharun is connected, but no valid configured-crop records are available for the "
            "latest day. This is a data-coverage gap, not an API outage."
        ),
        "API_UNREACHABLE": (
            "Dharun could not be reached. Previously stored market records are retained."
        ),
        "API_ERROR": (
            "Dharun returned an API or response error. Previously stored market records are retained."
        ),
        "STORED_DATA_STALE": (
            "The stored mandi observations are stale. They are retained but should not be treated "
            "as current prices."
        ),
        "NOT_CHECKED": "Dharun has not been checked yet; use Refresh Prices Now to check.",
    }.get(status, "Market data status is unknown; refresh to check Dharun.")


def _format_market_timestamp(value: str | None) -> str:
    if not value:
        return "not recorded"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return "invalid timestamp"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo("UTC"))
    return parsed.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d/%m/%Y %H:%M IST")


def _market_quotes(records: list[dict], crop: str) -> list[dict]:
    matches = [
        row
        for row in records
        if market_crop_name(row.get("commodity") or row.get("crop")) == market_crop_name(crop)
    ]
    market_keys = sorted(
        {(row["district"], row["market"]) for row in matches},
        key=lambda item: (item[0].casefold(), item[1].casefold()),
    )
    return [
        latest_market_quote(matches, crop, district=district, market=market)
        for district, market in market_keys
    ]


def _msp_references_for_crop(crop: str, msp_records: list[dict]) -> list[dict]:
    canonical = canonical_crop(crop)
    return [
        row
        for row in msp_records
        if canonical_crop(row.get("crop")) == canonical
        or any(
            canonical_crop(alias) == canonical
            for alias in str(row.get("aliases", "")).split("|")
        )
    ]


def money(value: float) -> str:
    return format_inr(value)


def display_indian_dataframe(frame: pd.DataFrame) -> pd.DataFrame:
    """Format INR columns for display while leaving source values untouched."""
    displayed = frame.copy()
    for column in displayed.columns:
        if "inr" in column.lower():
            displayed[column] = displayed[column].map(
                lambda value: format_inr(value) if pd.notna(value) else ""
            )
    return displayed


def _load_selected_soil_profile() -> None:
    district = st.session_state["farm_saved_soil_profile"]
    profile = st.session_state["district_soil_profiles"].get(district)
    if profile is not None:
        st.session_state["farm_district"] = profile["district"]
        st.session_state["farm_soil"] = profile["soil_type"]
        st.session_state["farm_soil_ph"] = profile["soil_ph"]
        st.session_state["farm_soil_moisture_pct"] = profile["soil_moisture_pct"]
        st.session_state["farm_soil_source_notes"] = profile["source_notes"]


def _load_farm_profile() -> None:
    profile_id = st.session_state.get("farm_profile_selected")
    profile = st.session_state.get("farm_profiles", {}).get(profile_id)
    if profile is None:
        st.session_state["farm_active_profile_id"] = None
        return
    st.session_state["farm_active_profile_id"] = profile_id
    st.session_state["farm_district"] = profile.get("district", "")
    st.session_state["farm_village"] = profile.get("village", "")
    st.session_state["farm_soil_group"] = profile.get("soil_group", "Other / Unknown")
    st.session_state["farm_soil_texture"] = profile.get("soil_texture", "Other / Unknown")
    st.session_state["farm_soil_ph"] = profile.get("soil_ph")
    st.session_state["farm_soil_moisture_pct"] = profile.get("soil_moisture_pct")
    st.session_state["farm_soil_depth_cm"] = profile.get("soil_depth_cm")
    st.session_state["farm_soil_organic_carbon_pct"] = profile.get("organic_carbon_pct")
    st.session_state["farm_soil_n_status"] = profile.get("nitrogen_status") or "Unknown"
    st.session_state["farm_soil_p_status"] = profile.get("phosphorus_status") or "Unknown"
    st.session_state["farm_soil_k_status"] = profile.get("potassium_status") or "Unknown"
    st.session_state["farm_soil_ec"] = profile.get("electrical_conductivity_ds_m")
    st.session_state["farm_soil_test_date"] = profile.get("soil_test_date") or ""
    st.session_state["farm_soil_data_source"] = profile.get("data_source", "Unknown")
    st.session_state["farm_measurement_notes"] = profile.get("measurement_notes", "")
    st.session_state["farm_area_unit"] = profile.get("land_unit", "Acre")
    st.session_state["farm_area_value"] = profile.get("area_value", 2.0)
    st.session_state["farm_water"] = profile.get("available_irrigation_water_mm") or 0
    st.session_state["farm_irrigation_type"] = profile.get("irrigation_type", "Rainfed")
    st.session_state["farm_season"] = profile.get("season", "Rabi")


def _update_local_area_confirmation(
    key_prefix: str,
    unit: str,
    district: str,
    village: str,
    hectares_per_unit: float,
    source: str,
) -> None:
    snapshot_key = f"{key_prefix}_verified_snapshot"
    if st.session_state[f"{key_prefix}_verified"]:
        st.session_state[snapshot_key] = (
            unit,
            district.strip(),
            village.strip(),
            float(hectares_per_unit),
            source.strip(),
        )
    else:
        st.session_state.pop(snapshot_key, None)


def render_area_input(label: str, *, key_prefix: str, default_value: float) -> float | None:
    unit = st.selectbox("Land area unit", AREA_UNITS, key=f"{key_prefix}_unit")
    area_args = {
        "min_value": 0.1,
        "max_value": 500.0,
        "step": 0.1,
        "key": f"{key_prefix}_value",
    }
    if f"{key_prefix}_value" not in st.session_state:
        area_args["value"] = default_value
    value = st.number_input(label, **area_args)
    local_conversion = None
    if unit in ("Bigha", "Biswa"):
        st.caption(
            f"{unit} size varies by locality. Enter a factor verified for this specific "
            "district and village; no Madhya Pradesh-wide value is assumed."
        )
        district = st.text_input("District", key=f"{key_prefix}_district")
        village = st.text_input("Village", key=f"{key_prefix}_village")
        hectares_per_unit = st.number_input(
            f"Verified hectares per {unit}",
            min_value=0.0,
            value=0.0,
            step=0.001,
            format="%.4f",
            key=f"{key_prefix}_hectares_per_local_unit",
        )
        source = st.text_input(
            "Verification source",
            placeholder="Local land record or authority consulted",
            key=f"{key_prefix}_verification_source",
        )
        verified_key = f"{key_prefix}_verified"
        verified = st.checkbox(
            "I verified this conversion for the district and village above",
            key=verified_key,
            on_change=_update_local_area_confirmation,
            args=(key_prefix, unit, district, village, hectares_per_unit, source),
        )
        current_details = (
            unit,
            district.strip(),
            village.strip(),
            float(hectares_per_unit),
            source.strip(),
        )
        verified = verified and st.session_state.get(
            f"{key_prefix}_verified_snapshot"
        ) == current_details
        if st.session_state[verified_key] and not verified:
            st.warning("The locality, unit, factor, or source changed; uncheck and re-check to confirm the updated conversion.")
        local_conversion = LocalAreaConversion(
            unit=unit,
            district=district,
            village=village,
            hectares_per_unit=hectares_per_unit,
            source=source,
            verified=verified,
        )
    try:
        return area_to_hectares(value, unit, local_conversion=local_conversion)
    except ValueError as error:
        st.warning(str(error))
        return None


def render_crop_tab(crops: pd.DataFrame) -> None:
    st.subheader("Farm profile")
    st.caption("Rule-based demo profile. Crop ranges and recommendations are illustrative, not verified agronomic guidance.")
    saved_profiles = st.session_state.district_soil_profiles
    st.selectbox(
        "Load saved district soil profile",
        ["Current inputs", *sorted(saved_profiles)],
        key="farm_saved_soil_profile",
        on_change=_load_selected_soil_profile,
        help="Saved profiles are user-entered and retained only in this session.",
    )
    left, right = st.columns(2)
    with left:
        st.text_input("Farm district", key="farm_district")
        st.selectbox("Soil type", ["Loamy", "Clay", "Sandy"], key="farm_soil")
        st.selectbox("Growing season", ["Kharif", "Rabi", "Zaid"], key="farm_season")
        soil_ph = st.number_input(
            "Measured soil pH (optional)",
            min_value=0.0,
            max_value=14.0,
            value=None,
            step=0.1,
            key="farm_soil_ph",
            help="Enter a soil-test result if available; this app does not infer pH from district.",
        )
        soil_moisture_pct = st.number_input(
            "Measured soil moisture (%) (optional)",
            min_value=0.0,
            max_value=100.0,
            value=None,
            step=1.0,
            key="farm_soil_moisture_pct",
            help="Enter a reading from your own instrument or test and note its method before saving.",
        )
        source_notes = st.text_input(
            "Soil test source or measurement notes",
            key="farm_soil_source_notes",
        )
        if st.button("Save district soil profile", key="save_district_soil_profile"):
            try:
                st.session_state.district_soil_profiles = save_district_soil_profile(
                    st.session_state.district_soil_profiles,
                    district=st.session_state.farm_district,
                    soil_type=st.session_state.farm_soil,
                    soil_ph=soil_ph,
                    soil_moisture_pct=soil_moisture_pct,
                    source_notes=source_notes,
                )
                st.success("Saved this user-entered, unverified soil profile for the current session.")
            except ValueError as error:
                st.error(str(error))
    with right:
        area_ha = render_area_input(
            "Farm area",
            key_prefix="farm_area",
            default_value=2.0,
        )
        st.number_input(
            "Available irrigation water (mm)",
            min_value=0,
            max_value=2000,
            step=25,
            key="farm_water",
            help="User estimate for the growing period. Add locally forecast rainfall below only if available.",
        )
        include_weather = st.checkbox(
            "Include a locally checked weather forecast",
            key="farm_include_weather",
            help="No live weather feed is connected; values entered here are not fetched or verified.",
        )
        rainfall_mm = 0.0
        weather_temperature_c = None
        if include_weather:
            forecast_rainfall = st.number_input(
                "Forecast rainfall total (mm, optional)",
                min_value=0.0,
                value=None,
                step=5.0,
                key="farm_forecast_rainfall_mm",
            )
            weather_temperature_c = st.number_input(
                "Forecast mean temperature (°C, optional)",
                min_value=-20.0,
                max_value=60.0,
                value=None,
                step=1.0,
                key="farm_forecast_temperature_c",
            )
            if forecast_rainfall is not None:
                rainfall_mm = forecast_rainfall
            st.caption("Forecast ranges in the crop catalog are synthetic; use this only to explore a scenario.")
    if area_ha is None:
        return
    st.caption(f"Farm area normalized for calculations: {area_ha:.3f} hectares.")

    soil_profile = st.session_state.district_soil_profiles.get(
        st.session_state.farm_district.strip()
    )
    if soil_profile:
        st.caption(
            f"District profile: {soil_profile['district']} · {soil_profile['provenance']} "
            f"· notes: {soil_profile['source_notes']}"
        )

    ranked = recommend_crops(
        crops.to_dict("records"),
        soil=st.session_state.farm_soil,
        season=st.session_state.farm_season,
        water_mm=int(st.session_state.farm_water),
        soil_ph=soil_ph,
        soil_moisture_pct=soil_moisture_pct,
        rainfall_mm=rainfall_mm,
        weather_temperature_c=weather_temperature_c,
    )
    st.subheader("Crop recommendation")
    if not ranked:
        st.info("No crop profiles are available yet. Add reviewed crop data to continue.")
        return
    for crop in ranked[:3]:
        st.markdown(
            f"**{crop['crop']}** · {crop['score']}/{crop['criteria_count']} sample fit checks  \n"
            f"{' · '.join(crop['reasons'])}"
        )
    st.caption(
        f"Rule-based scenario only; sample ranges and calendar source: {AGRONOMY_SAMPLE_PROVENANCE} "
        "Validate with a local agriculture expert before planting."
    )

    top_crop = ranked[0]
    npk = nutrient_requirements(top_crop, area_ha)
    st.subheader(f"Illustrative NPK planning reference · {top_crop['crop']}")
    st.dataframe(
        pd.DataFrame(
            [
                {"Nutrient": nutrient, "Sample rate (kg/ha)": npk[f"{nutrient}_kg_per_ha"],
                 f"Illustrative amount for {area_ha:g} ha (kg)": npk[f"{nutrient}_kg_total"]}
                for nutrient in ("N", "P2O5", "K2O")
            ]
        ),
        width="stretch",
        hide_index=True,
        alt=f"Illustrative nitrogen, phosphate and potash planning rates for {top_crop['crop']}",
    )
    st.warning(
        "These synthetic NPK values are not a fertilizer prescription. Use the current Soil Health Card, "
        "product labels and local agronomist guidance; do not apply fertilizer from this demo alone."
    )

    st.subheader("Seasonal crop calendar")
    season_rows = [
        {
            "Crop": row["crop"],
            "Season": row["seasons"],
            "Illustrative sowing window": row["sowing_window"],
            "Status": row["reference_status"],
        }
        for row in crops.to_dict("records")
        if st.session_state.farm_season.lower()
        in [season.strip().lower() for season in str(row["seasons"]).split(",")]
    ]
    st.dataframe(
        pd.DataFrame(season_rows),
        width="stretch",
        hide_index=True,
        alt="Synthetic, unverified crop calendar entries for the selected season",
    )
    st.caption("Season and sowing windows are starter examples, not an official Madhya Pradesh crop calendar.")


def _render_msp_reference(crop: str, msp_records: list[dict]) -> None:
    references = _msp_references_for_crop(crop, msp_records)
    if not references:
        if canonical_crop(crop) == "Garlic":
            st.caption("No verified garlic MSP reference is configured; no MSP value is inferred.")
        return
    for reference in references:
        st.caption(
            f"Announced government MSP reference: "
            f"{money(reference['value_inr_per_quintal'])}/quintal · "
            f"{reference['season']} {reference['marketing_year']} · "
            f"notification {format_indian_date(reference['notification_date'])} · "
            f"[PIB source]({reference['source_url']}). "
            "This does not guarantee procurement or establish that the reference matches this arrival."
        )


def _render_msp_comparison(
    crop: str,
    modal_price: float,
    msp_records: list[dict],
    *,
    key: str,
) -> None:
    references = _msp_references_for_crop(crop, msp_records)
    if not references:
        return
    labels = {
        f"{row['season']} {row['marketing_year']} — {money(row['value_inr_per_quintal'])}/quintal": row
        for row in references
    }
    selected = st.selectbox(
        "Compare with announced MSP reference",
        ["No comparison selected", *labels],
        key=key,
        help="Select the crop season and marketing year you intend to compare; MSP procurement is not guaranteed.",
    )
    if selected == "No comparison selected":
        return
    reference = labels[selected]
    comparison = compare_mandi_price_with_msp(
        crop,
        modal_price,
        season=reference["season"],
        marketing_year=reference["marketing_year"],
        msp_records=msp_records,
    )
    if comparison is None:
        st.caption("No verified MSP reference is available for that crop season and marketing year.")
        return
    left, right = st.columns(2)
    left.metric(
        "Modal price minus announced MSP (₹/quintal)",
        money(comparison["difference_inr_per_quintal"]),
    )
    right.metric("Difference from announced MSP", f"{comparison['difference_percentage']:.1f}%")
    st.caption(
        f"Compared with {reference['season']} {reference['marketing_year']} announced MSP. "
        "This is a price comparison only; it does not imply government procurement."
    )


def render_profit_tab(
    crops: pd.DataFrame,
    market_snapshot: dict,
    msp_records: list[dict],
) -> None:
    st.subheader("Profit scenario")
    crop_names = crops["crop"].tolist()
    if not crop_names:
        st.info("Add crop assumptions to the sample catalog to use this simulator.")
        return
    chosen = st.selectbox("Crop", crop_names, key="profit_crop")
    crop = crops.loc[crops["crop"] == chosen].iloc[0].to_dict()
    area = render_area_input(
        "Area",
        key_prefix="profit_area",
        default_value=2.0,
    )
    if area is None:
        return
    yield_factor = st.slider("Yield scenario (% of catalog assumption)", 50, 150, 100, 5)
    yield_metric_tonnes_per_ha = float(crop["expected_yield_metric_tonnes_per_hectare"])
    yield_unit = st.selectbox("Show catalog yield as", WEIGHT_UNITS, index=2)
    displayed_yield = convert_weight(yield_metric_tonnes_per_ha, "Metric Tonne", yield_unit)
    st.caption(
        f"Catalog yield: {displayed_yield:g} {yield_unit.lower()}/hectare "
        f"(stored and calculated as {yield_metric_tonnes_per_ha:g} metric tonnes/hectare)."
    )
    quotes = [row for row in _market_quotes(market_snapshot["records"], chosen) if row]
    quote = None
    if quotes:
        quote_labels = {
            f"{row['market']} — {row['district']} · {format_indian_date(row['arrival_date'])}": row
            for row in quotes
        }
        selected_quote = st.selectbox(
            "Market quote",
            list(quote_labels),
            key="profit_market_quote",
        )
        quote = quote_labels[selected_quote]
        use_market_quote = st.segmented_control(
            "Price basis",
            ["Dharun mandi modal price", "Farmer-provided manual price scenario"],
            default="Dharun mandi modal price",
            key="profit_price_basis",
        )
    else:
        use_market_quote = "Farmer-provided manual price scenario"
    if quote and use_market_quote == "Dharun mandi modal price":
        price = float(quote["modal_price_inr_per_quintal"])
        st.metric("Dharun mandi modal price (₹/quintal)", money(price))
        st.caption(
            f"{quote['market']}, {quote['district']} · "
            f"arrival {format_indian_date(quote['arrival_date'])} · "
            f"fetched {_format_market_timestamp(quote['fetched_at'])} · {quote['source']}"
        )
    else:
        price = st.number_input(
            "Farmer-provided expected farmgate price (₹/quintal)",
            min_value=0.0,
            value=float(crop["price_inr_per_quintal"]),
            step=100.0,
            help="This is a farmer-entered scenario, not a live API price. The starting catalog value is illustrative.",
        )
    _render_msp_reference(chosen, msp_records)
    estimate = estimate_profit(
        crop,
        area_ha=area,
        yield_factor=yield_factor / 100,
        price_per_quintal=price,
    )
    a, b, c = st.columns(3)
    a.metric("Illustrative revenue", money(estimate["revenue"]))
    b.metric("Illustrative cost", money(estimate["cost"]))
    c.metric("Gross margin", money(estimate["gross_margin"]))
    input_costs = input_cost_breakdown(crop, area)
    input_cost_rows = [
        {"Cost component": name, "Illustrative amount": money(value)}
        for name, value in input_costs["inputs"].items()
    ]
    input_cost_rows.extend(
        [
            {"Cost component": "Other cultivation costs", "Illustrative amount": money(input_costs["other_cost"])},
            {"Cost component": "All-in catalog cost", "Illustrative amount": money(input_costs["total_cost"])},
        ]
    )
    st.dataframe(
        pd.DataFrame(input_cost_rows),
        width="stretch",
        hide_index=True,
        alt=f"Illustrative seed, fertilizer, pesticide and other costs for {chosen}",
    )
    st.caption(
        f"Seed/fertilizer/pesticide entries: {AGRONOMY_SAMPLE_PROVENANCE} "
        "Prices are not local quotes. Listed components are included within, not added to, the catalog all-in cost."
    )
    st.caption(
        f"Formula: {area:g} ha × {yield_metric_tonnes_per_ha:g} metric tonnes/ha × "
        f"{yield_factor}% yield × 10 quintals/metric tonne × {money(price)}/quintal − "
        f"{money(estimate['cost'])} estimated costs. "
        "Excludes finance, labor variation, taxes, transport and price uncertainty."
    )


def render_mandi_tab(
    market_snapshot: dict,
    mandi_demo: pd.DataFrame,
    msp_records: list[dict],
    settings: MarketSettings,
    market_config: dict,
) -> dict:
    st.subheader("Mandi prices")
    if st.button(
        "Refresh prices",
        icon=":material/refresh:",
        key="refresh_dharun_market_prices",
    ):
        try:
            with st.spinner("Fetching the latest available records from Dharun India API…"):
                market_snapshot = refresh_market_prices(settings)
        except (MarketCacheError, OSError, ValueError) as error:
            market_snapshot = {**market_snapshot, "error": str(error)}
        sync_result = market_snapshot.get("sync_result", {})
        if market_snapshot.get("error"):
            st.error(
                "Market refresh failed; previously stored records were retained. "
                + market_snapshot["error"]
            )
        else:
            st.success(
                f"Refresh completed: {sync_result.get('new_or_updated_count', 0)} "
                "new or updated records; "
                f"{sync_result.get('total_stored_count', len(market_snapshot['records']))} "
                "validated records stored."
            )

    records = market_snapshot["records"]
    st.caption(
        f"Provider: Dharun India API · fetch time: "
        f"{_format_market_timestamp(market_snapshot.get('fetched_at'))} · "
        f"last successful sync: "
        f"{_format_market_timestamp(market_snapshot.get('last_successful_sync_at'))} · "
        f"cache TTL: {market_snapshot['cache_ttl_seconds']} seconds · prices: ₹/quintal"
    )
    provider_meta = market_snapshot.get("source_metadata", {}).get(
        "commodity_response", {}
    )
    source_info = provider_meta.get("source", {}) if isinstance(provider_meta, dict) else {}
    if isinstance(source_info, dict) and source_info.get("attribution"):
        st.caption(f"Upstream attribution: {source_info['attribution']}")
    status_column, report_column = st.columns(2)
    status_column.metric("Data availability", market_snapshot["availability_status"])
    report_column.metric(
        "Latest mandi arrival/report date",
        format_indian_date(market_snapshot["latest_observation_date"])
        if market_snapshot.get("latest_observation_date")
        else "Unavailable",
    )
    status_message = _market_status_message(market_snapshot["availability_status"])
    if market_snapshot["availability_status"] == "API_CONNECTED_DATA_AVAILABLE":
        st.success(status_message)
    elif market_snapshot["availability_status"] == "API_CONNECTED_NO_MATCHING_DATA":
        st.info(status_message)
    elif market_snapshot["availability_status"] == "API_UNREACHABLE":
        st.warning(status_message)
    elif market_snapshot["availability_status"] in {"API_ERROR", "STORED_DATA_STALE"}:
        st.warning(status_message)
    else:
        st.caption(status_message)
    if market_snapshot.get("stale"):
        st.warning(
            "The latest API-reported mandi date is stale "
            f"(threshold: {market_snapshot['stale_threshold_hours']:g} hours)."
        )
    if market_snapshot.get("error"):
        st.warning(market_snapshot["error"])

    diagnostics = market_snapshot.get("diagnostics", {})
    if diagnostics:
        with st.expander("Latest refresh diagnostics"):
            st.caption(
                f"API connection: {diagnostics.get('api_connection_result', 'not recorded')} · "
                f"requested {diagnostics.get('requested_commodity_count', 0)} commodities across "
                f"{diagnostics.get('requested_district_count', 0)} districts using "
                f"{len(diagnostics.get('district_queries', []))} provider district names; "
                f"also queried {len(diagnostics.get('market_queries', []))} named markets."
            )
            count_columns = st.columns(4)
            count_columns[0].metric("Received", diagnostics.get("received_record_count", 0))
            count_columns[1].metric("Valid", diagnostics.get("valid_record_count", 0))
            count_columns[2].metric("Rejected", diagnostics.get("rejected_record_count", 0))
            count_columns[3].metric("Stored", diagnostics.get("stored_record_count", 0))
            if diagnostics.get("no_data_reason"):
                st.info(diagnostics["no_data_reason"])
            district_coverage = diagnostics.get("district_coverage", [])
            if district_coverage:
                available_district_count = sum(
                    item.get("status") == "Available" for item in district_coverage
                )
                st.caption(
                    f"District coverage in the latest response: {available_district_count} "
                    f"of {len(district_coverage)} districts had valid prices. "
                    "A district without records here may still have older stored history."
                )
                st.dataframe(
                    pd.DataFrame(district_coverage),
                    width="stretch",
                    hide_index=True,
                    alt="Latest-response mandi price coverage by Madhya Pradesh district",
                )
            crop_checks = diagnostics.get("configured_crop_checks", [])
            if crop_checks:
                st.dataframe(
                    pd.DataFrame(crop_checks),
                    width="stretch",
                    hide_index=True,
                    alt="Configured crop names checked against Dharun's commodity list and price records",
                )

    with st.expander("Discover all commodities reported by Dharun"):
        st.caption(
            "This separate provider discovery does not add commodities to the farmer dashboard "
            "or its configured crop list."
        )
        if st.button(
            "Check all Madhya Pradesh commodities",
            key="discover_all_dharun_commodities",
        ):
            try:
                st.session_state["dharun_commodity_discovery"] = (
                    discover_dharun_commodities(
                        settings=settings,
                        state=market_config["state"],
                    )
                )
                st.session_state.pop("dharun_commodity_discovery_error", None)
            except (DharunAPIError, ValueError) as error:
                st.session_state["dharun_commodity_discovery_error"] = str(error)
        if st.session_state.get("dharun_commodity_discovery_error"):
            st.warning(st.session_state["dharun_commodity_discovery_error"])
        discovery = st.session_state.get("dharun_commodity_discovery")
        if discovery:
            discovered = discovery["commodities"]
            if discovered:
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Commodity reported by Dharun": item["commodity"],
                                "Reported market count": item["reported_market_count"],
                            }
                            for item in discovered
                        ]
                    ),
                    width="stretch",
                    hide_index=True,
                    alt="All commodities Dharun reports for Madhya Pradesh and their reported market counts",
                )
            else:
                st.info("Dharun returned no commodity names for Madhya Pradesh.")

    state = st.selectbox("State", [market_config["state"]], key="mandi_state")
    district_options = [
        "Select a district",
        *sorted(set(market_config["districts"]), key=str.casefold),
    ]
    if st.session_state.get("mandi_district") not in district_options:
        st.session_state["mandi_district"] = district_options[0]
    filter_columns = st.columns(4)
    district = filter_columns[0].selectbox(
        "District",
        district_options,
        key="mandi_district",
        on_change=_reset_mandi_crop_selection,
    )

    available_crops: list[str] = []
    crop_availability_error: Exception | None = None
    if district != "Select a district":
        try:
            with st.spinner("Loading crops with available prices for this district…"):
                available_crops = get_available_crops_by_district(
                    district,
                    records=records,
                )
        except (MarketCacheError, OSError, TypeError, ValueError) as error:
            crop_availability_error = error

    crop_options = [ALL_AVAILABLE_CROPS, *available_crops]
    if available_crops:
        st.session_state["mandi_crop"] = _mandi_crop_selection_for_options(
            st.session_state.get("mandi_crop"), available_crops
        )
        crop = filter_columns[1].selectbox(
            "Crop", crop_options, key="mandi_crop"
        )
    else:
        st.session_state["mandi_crop"] = None
        filter_columns[1].selectbox(
            "Crop",
            [],
            index=None,
            placeholder=(
                "No available crops"
                if district != "Select a district"
                else "Select a district first"
            ),
            disabled=True,
            key="mandi_crop",
        )
        if crop_availability_error is not None:
            st.error(f"Could not load crop availability: {crop_availability_error}")
        elif district == "Select a district":
            st.caption("Select a district to see crops with available prices.")
        else:
            district_coverage = next(
                (
                    item
                    for item in market_snapshot.get("diagnostics", {}).get(
                        "district_coverage", []
                    )
                    if item.get("district") == district
                ),
                None,
            )
            if district_coverage and district_coverage.get("status") != "Available":
                last_checked = _format_market_timestamp(
                    market_snapshot.get("last_successful_sync_at")
                )
                st.info(
                    f"No crops with available price data for {district}. "
                    "The latest sync checked this district, but Dharun returned no "
                    f"valid mandi price records. Last checked: {last_checked}."
                )
            else:
                st.info("No crops with available price data for this district.")
        crop = None

    matching = [
        row
        for row in records
        if row["state"] == state
        and district != "Select a district"
        and row["district"] == district
        and (crop == ALL_AVAILABLE_CROPS or row["crop"] == crop)
    ]
    market_options = [
        "All markets",
        *sorted({row["market"] for row in matching}, key=str.casefold),
    ]
    market = filter_columns[2].selectbox("Market", market_options, key="mandi_market")
    matching = [
        row for row in matching if market == "All markets" or row["market"] == market
    ]
    date_options = [
        "All dates",
        *sorted({row["arrival_date"] for row in matching}, reverse=True),
    ]
    report_date = filter_columns[3].selectbox(
        "Arrival/report date",
        date_options,
        key="mandi_report_date",
        format_func=lambda value: (
            format_indian_date(value) if value != "All dates" else value
        ),
    )
    filtered = [
        row
        for row in matching
        if report_date == "All dates" or row["arrival_date"] == report_date
    ]

    if filtered:
        latest = max(filtered, key=lambda row: (row["arrival_date"], row["fetched_at"]))
        metric_columns = st.columns(3)
        metric_columns[0].metric(
            "Minimum price (₹/quintal)",
            money(latest["min_price_inr_per_quintal"])
            if latest["min_price_inr_per_quintal"] is not None
            else "Not reported",
        )
        metric_columns[1].metric(
            "Maximum price (₹/quintal)",
            money(latest["max_price_inr_per_quintal"])
            if latest["max_price_inr_per_quintal"] is not None
            else "Not reported",
        )
        metric_columns[2].metric(
            "Modal price (₹/quintal)",
            money(latest["modal_price_inr_per_quintal"]),
        )
        st.caption(
            f"{latest['commodity']} · {latest['market']}, {latest['district']} · "
            f"arrival/report date {format_indian_date(latest['arrival_date'])} · "
            f"fetched {_format_market_timestamp(latest['fetched_at'])} · {latest['source']}"
        )
        st.caption(f"Selected variety: {latest.get('variety') or 'Not reported'}")
        if crop not in {None, ALL_AVAILABLE_CROPS}:
            _render_msp_reference(crop, msp_records)
            _render_msp_comparison(
                crop,
                latest["modal_price_inr_per_quintal"],
                msp_records,
                key="mandi_msp_reference",
            )
        history = pd.DataFrame(filtered).sort_values("arrival_date")
        history["arrival_date"] = pd.to_datetime(history["arrival_date"])
        st.line_chart(
            history.set_index("arrival_date")["modal_price_inr_per_quintal"],
            y_label="₹ / quintal",
            alt="Dharun API mandi modal prices for the selected filters",
        )
        table = history[
            [
                "arrival_date",
                "min_price_inr_per_quintal",
                "modal_price_inr_per_quintal",
                "max_price_inr_per_quintal",
                "market",
                "commodity",
                "variety",
                "source",
            ]
        ].copy()
        table["arrival_date"] = table["arrival_date"].map(format_indian_date)
        st.dataframe(
            display_indian_dataframe(table),
            width="stretch",
            hide_index=True,
            alt="Dharun API reported mandi prices for the selected filters",
        )
        if market_snapshot.get("stats") or market_snapshot.get("sync_result"):
            stats = market_snapshot.get("sync_result") or market_snapshot.get("stats", {})
            st.caption(
                f"Last refresh normalization: {stats.get('valid_count', 0)} accepted, "
                f"{stats.get('duplicate_count', 0)} duplicates removed, "
                f"{stats.get('invalid_count', 0)} invalid/out-of-scope rows skipped."
            )
    else:
        if records and available_crops:
            st.info(
                "No stored Dharun records match the selected filters. Choose another district, "
                "crop, market, or arrival date."
            )
        elif not records and district == "Select a district":
            no_data_reason = market_snapshot.get("no_data_reason") or (
                "No validated Dharun market records are currently stored."
            )
            st.info(
                no_data_reason
                + " No demo price or substitute market record is used."
            )

    if st.checkbox(
        "Show illustrative demo history (separate from official data)",
        value=False,
        key="show_demo_mandi_history",
    ):
        st.subheader("Illustrative demo history — not market data")
        st.metric("Demo data status", "DEMO")
        if mandi_demo.empty:
            st.info("No demo history is available.")
        else:
            demo_crop = st.selectbox(
                "Demo crop",
                sorted(mandi_demo["crop"].unique()),
                key="mandi_demo_crop",
            )
            demo_filtered = mandi_demo[mandi_demo["crop"] == demo_crop].copy()
            demo_filtered["date"] = pd.to_datetime(demo_filtered["date"])
            st.metric(
                "Demo modal price (₹/quintal)",
                money(latest_price(demo_filtered.to_dict("records"))),
            )
            st.line_chart(
                demo_filtered.set_index("date")["modal_price_inr_per_quintal"],
                y_label="₹ / quintal",
                alt=f"Illustrative demo prices for {demo_crop}",
            )
            st.caption(
                "These sample observations are fabricated for demonstration and are never "
                "combined with provider data or used as a forecast."
            )
    return market_snapshot


def render_sell_store_tab(
    market_snapshot: dict,
    market_config: dict,
    msp_records: list[dict],
) -> None:
    st.subheader("Sell now or store?")
    records = market_snapshot["records"]
    crop_options = sorted(
        {
            item["name"] for item in market_config["commodities"]
        }
        | {row["crop"] for row in records}
    )
    crop = st.selectbox("Crop", crop_options, key="sell_crop")
    quotes = [row for row in _market_quotes(records, crop) if row]
    quote = None
    if quotes:
        quote_labels = {
            f"{row['market']} — {row['district']} · {format_indian_date(row['arrival_date'])}": row
            for row in quotes
        }
        selected_quote = st.selectbox(
            "Market",
            list(quote_labels),
            key="sell_market_quote",
        )
        quote = quote_labels[selected_quote]
        price_basis = st.segmented_control(
            "Current price basis",
            ["Dharun mandi modal price", "Farmer-provided local quote"],
            default="Dharun mandi modal price",
            key="sell_price_basis",
        )
    else:
        price_basis = "Farmer-provided local quote"
        st.info(
            "No Dharun record is available for this crop. Enter a farmer-provided local quote; "
            "no demo price is substituted."
        )
    if quote and price_basis == "Dharun mandi modal price":
        current = float(quote["modal_price_inr_per_quintal"])
        st.metric("Dharun mandi modal price (₹/quintal)", money(current))
        st.caption(
            f"{quote['market']}, {quote['district']} · "
            f"arrival {format_indian_date(quote['arrival_date'])} · "
            f"fetched {_format_market_timestamp(quote['fetched_at'])} · {quote['source']}"
        )
    else:
        current = st.number_input(
            "Farmer-provided current local quote (₹/quintal)",
            min_value=0.0,
            value=0.0,
            step=25.0,
            help="Enter a local quote you checked. This value is not supplied by the API.",
        )
    if current <= 0:
        st.info("Enter a positive current price before calculating a sell-or-store scenario.")
        return
    _render_msp_reference(crop, msp_records)
    _render_msp_comparison(
        crop,
        current,
        msp_records,
        key="sell_msp_reference",
    )
    history = [
        row
        for row in records
        if market_crop_name(row.get("commodity") or row.get("crop")) == market_crop_name(crop)
    ]
    if history:
        history_frame = pd.DataFrame(history).sort_values("arrival_date")
        history_frame["arrival_date"] = pd.to_datetime(history_frame["arrival_date"])
        st.line_chart(
            history_frame.set_index("arrival_date")["modal_price_inr_per_quintal"],
            y_label="₹ / quintal",
            alt=f"Stored Dharun mandi history for {crop}",
        )
    quantity_unit = st.selectbox("Weight unit", WEIGHT_UNITS, index=1)
    quantity = st.number_input(
        f"Quantity ({quantity_unit.lower()})",
        min_value=0.1,
        max_value=100000.0,
        value=20.0,
        step=1.0,
    )
    days = st.slider("Storage period (days)", 1, 90, 20)
    future_price = st.number_input(
        "Farmer-entered expected future price scenario (₹/quintal)",
        min_value=0.0,
        value=0.0,
        step=25.0,
        help="This is an assumption you enter, not a forecast or provider estimate.",
    )
    storage_cost = st.number_input("Storage cost (₹/quintal/day)", min_value=0.0, value=0.5, step=0.1)
    sell_transport = st.number_input(
        "Transport cost to sell now (₹/quintal)", min_value=0.0, value=0.0, step=5.0
    )
    store_transport = st.number_input(
        "Transport cost after storage (₹/quintal)", min_value=0.0, value=0.0, step=5.0
    )
    handling_cost = st.number_input(
        "Handling cost (₹/quintal)", min_value=0.0, value=0.0, step=5.0
    )
    loss_pct = st.slider("Estimated quality/weight loss (%)", 0, 30, 3)
    quantity_quintals = convert_weight(quantity, quantity_unit, "Quintal")
    result = compare_sell_or_store(
        quantity_quintals=quantity_quintals,
        current_price=current,
        future_price=future_price,
        storage_days=days,
        storage_cost_per_quintal_day=storage_cost,
        loss_fraction=loss_pct / 100,
        sell_transport_cost_per_quintal=sell_transport,
        store_transport_cost_per_quintal=store_transport,
        handling_cost_per_quintal=handling_cost,
    )
    left, middle, right = st.columns(3)
    left.metric("Sell now (gross)", money(result["sell_now_gross"]))
    middle.metric("Net selling value", money(result["sell_now"]))
    right.metric("Storage scenario (net)", money(result["store_net"]))
    st.info(f"On these assumptions: **{result['recommendation']}** (difference {money(abs(result['difference']))}).")
    st.caption(
        "Scenario comparison only. Future price, storage, transport, handling and loss are "
        "user-entered assumptions, not forecasts or guaranteed outcomes."
    )


def render_storage_tab(warehouses: pd.DataFrame) -> None:
    st.subheader("Storage directory")
    st.caption("Illustrative listings only. Availability, rates and facility details have not been verified.")
    districts = ["All"] + sorted(warehouses["district"].unique().tolist())
    district = st.selectbox("District", districts)
    crop = st.selectbox("Storage for", ["Any", "Wheat", "Tomato", "Chickpea"])
    max_rate = st.slider("Maximum listed rate (₹/quintal/month)", 0, 500, 200, 10)
    results = search_storage(warehouses.to_dict("records"), district=district, crop=crop, max_rate=max_rate)
    if results:
        st.dataframe(
            display_indian_dataframe(pd.DataFrame(results)),
            width="stretch",
            hide_index=True,
            alt="Illustrative storage facilities matching the selected filters",
        )
        st.info("Contact details are intentionally omitted. Confirm terms and safety directly with a verified provider.")
    else:
        st.info("No sample facilities match those filters. Try another district or rate.")


def render_health_tab() -> None:
    st.subheader("Crop-health guide")
    st.warning(
        "Not a diagnosis. This demo cannot identify disease or prescribe treatment. "
        "For crop loss or chemical decisions, contact a qualified local agriculture officer/KVK."
    )
    symptoms = st.text_area("Describe visible symptoms", placeholder="Example: lower leaves turning yellow after heavy rain")
    if st.button("Show general next steps", type="primary"):
        guidance = get_guidance(symptoms)
        st.markdown(f"**Possible area to investigate:** {guidance['topic']}")
        st.write(guidance["next_steps"])
        st.caption("Do not apply pesticides or mix chemicals based on this demo. Follow product labels and expert advice.")


def render_schemes_tab(schemes: pd.DataFrame) -> None:
    st.subheader("Schemes & insurance")
    st.warning("This catalog contains placeholders, not real scheme listings or eligibility decisions.")
    focus = st.selectbox("What are you exploring?", ["All", "Insurance", "Input support", "Credit", "Equipment"])
    filtered = schemes if focus == "All" else schemes[schemes["category"] == focus]
    if filtered.empty:
        st.info("No placeholder matches this category.")
    else:
        st.dataframe(
            filtered,
            width="stretch",
            hide_index=True,
            alt="Scheme and insurance placeholder records with verification status",
        )
    st.markdown(
        "Before applying, verify the current program, dates, documents and eligibility directly with "
        "the relevant government department or its official portal. Never pay an intermediary based on this demo."
    )


def render_machinery_tab(machinery: pd.DataFrame) -> None:
    st.subheader("Machinery")
    st.caption("Listings and rates are illustrative. Submitting the form does not contact a provider or reserve equipment.")
    district = st.selectbox("Service district", sorted(machinery["district"].unique()), key="machine_district")
    filtered = filter_machinery(machinery.to_dict("records"), district=district)
    st.dataframe(
        display_indian_dataframe(pd.DataFrame(filtered)),
        width="stretch",
        hide_index=True,
        alt="Illustrative machinery listings in the selected district",
    )
    with st.form("machinery_request"):
        selected = st.selectbox("Equipment of interest", [item["machine"] for item in filtered] or ["No listings"])
        requested_date = st.date_input(
            "Preferred date",
            value=date.today(),
            format="DD/MM/YYYY",
        )
        submitted = st.form_submit_button("Preview request")
    if submitted:
        if not filtered or selected == "No listings":
            st.info("There are no sample listings for this district.")
        else:
            st.success(
                f"Demo preview only: {selected} requested for "
                f"{format_indian_date(requested_date)}. No booking was made."
            )


def render_finance_tab() -> None:
    st.subheader("Farm cash flow")
    st.caption("Sample transactions are illustrative. New entries stay in this browser session only.")
    with st.form("finance_entry"):
        col1, col2, col3 = st.columns(3)
        label = col1.text_input("Description", placeholder="e.g., Seed purchase")
        category = col2.selectbox("Category", ["Crop sales", "Inputs", "Labor", "Transport", "Other"])
        amount = col3.number_input("Amount (₹)", min_value=1.0, value=1000.0, step=100.0)
        kind = st.segmented_control(
            "Entry type",
            ["Income", "Expense"],
            default="Income",
            key="finance_entry_type",
        )
        added = st.form_submit_button("Add demo transaction")
    if added:
        if not label.strip():
            st.error("Enter a description before adding a transaction.")
        else:
            st.session_state.finance_rows.append({
                "date": date.today().isoformat(),
                "description": label.strip(),
                "category": category,
                "type": kind,
                "amount_inr": amount,
            })
            st.success("Added to this session's demo ledger.")
    summary = summarize_finances(st.session_state.finance_rows)
    first, second, third = st.columns(3)
    first.metric("Demo income", money(summary["income"]))
    second.metric("Demo expenses", money(summary["expenses"]))
    third.metric("Net cash flow", money(summary["net"]))
    rows = pd.DataFrame(st.session_state.finance_rows)
    if not rows.empty:
        displayed_rows = display_indian_dataframe(rows)
        displayed_rows["date"] = displayed_rows["date"].map(format_indian_date)
        st.dataframe(
            displayed_rows,
            width="stretch",
            hide_index=True,
            alt="Session-only farm income and expense entries",
        )
    else:
        st.info("No transactions yet. Add an entry or load the sample ledger.")


def render_regional_standards_tab(crops: pd.DataFrame) -> None:
    st.subheader("Units & regional standards")
    st.caption(
        "Conversion outputs are calculated from the entered numeric values. "
        "Formats change presentation only; stored calculations remain numeric."
    )

    st.markdown(f"### Fertilizer dose ({HINDI_AGRICULTURAL_TERMS['fertilizer_dose']})")
    fertilizer_left, fertilizer_right = st.columns(2)
    fertilizer_value = fertilizer_left.number_input(
        "Fertilizer quantity",
        min_value=0.0,
        value=10.0,
        step=0.5,
        key="regional_fertilizer_value",
    )
    fertilizer_from = fertilizer_left.selectbox(
        "From fertilizer unit",
        FERTILIZER_UNITS,
        key="regional_fertilizer_from",
    )
    fertilizer_to = fertilizer_right.selectbox(
        "Convert fertilizer rate to",
        FERTILIZER_UNITS,
        index=1,
        key="regional_fertilizer_to",
    )
    fertilizer_result = convert_fertilizer_rate(
        fertilizer_value,
        fertilizer_from,
        fertilizer_to,
    )
    fertilizer_right.metric(
        "Equivalent fertilizer rate",
        f"{format_indian_number(fertilizer_result, 3)} {fertilizer_to}",
    )

    st.markdown(f"### Water & irrigation ({HINDI_AGRICULTURAL_TERMS['irrigation_requirement']})")
    water_left, water_right = st.columns(2)
    water_value = water_left.number_input(
        "Water volume",
        min_value=0.0,
        value=1000.0,
        step=100.0,
        key="regional_water_value",
    )
    water_from = water_left.selectbox(
        "From water unit",
        WATER_UNITS,
        key="regional_water_from",
    )
    water_to = water_right.selectbox(
        "Convert water volume to",
        WATER_UNITS,
        index=1,
        key="regional_water_to",
    )
    water_result = convert_water_volume(water_value, water_from, water_to)
    water_right.metric(
        "Equivalent water volume",
        f"{format_indian_number(water_result, 3)} {water_to}",
    )
    irrigated_area = st.number_input(
        "Irrigated area (hectares)",
        min_value=0.0,
        value=1.0,
        step=0.1,
        key="regional_irrigated_area",
    )
    irrigation_depth = st.number_input(
        "Irrigation depth (millimetres)",
        min_value=0.0,
        value=25.0,
        step=1.0,
        key="regional_irrigation_depth",
    )
    required_cubic_metres = irrigation_requirement(irrigated_area, irrigation_depth)
    st.metric(
        "Estimated irrigation volume",
        f"{format_indian_number(required_cubic_metres, 3)} cubic metres",
        help="1 mm applied over 1 hectare equals 10 cubic metres; this is a volume calculation, not an agronomic recommendation.",
    )
    st.caption(
        f"Equivalent volume: "
        f"{format_indian_number(convert_water_volume(required_cubic_metres, 'Cubic Metre', 'Litre'), 0)} litres."
    )

    st.markdown(f"### Distance ({HINDI_AGRICULTURAL_TERMS['distance']})")
    distance_left, distance_right = st.columns(2)
    distance_value = distance_left.number_input(
        "Distance",
        min_value=0.0,
        value=1.0,
        step=0.1,
        key="regional_distance_value",
    )
    distance_from = distance_left.selectbox(
        "From distance unit",
        DISTANCE_UNITS,
        key="regional_distance_from",
    )
    distance_to = distance_right.selectbox(
        "Convert distance to",
        DISTANCE_UNITS,
        index=1,
        key="regional_distance_to",
    )
    distance_result = convert_distance(distance_value, distance_from, distance_to)
    distance_right.metric(
        "Equivalent distance",
        f"{format_indian_number(distance_result, 3)} {distance_to.lower()}",
    )

    st.markdown("### Indian display formats")
    st.caption(
        f"Currency: {format_inr(100000)} · Number: {format_indian_number(1234567)} · "
        f"Date: {format_indian_date(date(2025, 3, 5))}"
    )
    glossary = pd.DataFrame(
        [
            {"English": term.replace("_", " ").title(), "Hindi": translation}
            for term, translation in HINDI_AGRICULTURAL_TERMS.items()
        ]
    )
    st.dataframe(
        glossary,
        width="stretch",
        hide_index=True,
        alt="Hindi translations for selected agricultural terms",
    )
    st.caption("This is a focused agricultural glossary, not a full Hindi translation of the interface.")

    st.markdown(
        f"### Madhya Pradesh district setup ({HINDI_AGRICULTURAL_TERMS['district']}, "
        f"{HINDI_AGRICULTURAL_TERMS['crop']}, {HINDI_AGRICULTURAL_TERMS['mandi']})"
    )
    st.warning(
        "No verified MP district, crop-suitability or mandi source is included. "
        "This form is a session-only configuration template; entered records remain unverified."
    )
    st.caption(
        "Enter district names from a source you trust. Crop choices come from the synthetic demo catalog "
        "and do not establish local suitability."
    )
    with st.form("mp_district_configuration"):
        district_name = st.text_input("District name")
        crop_options = crops["crop"].tolist() if "crop" in crops.columns else []
        selected_crops = st.multiselect("Crop options from demo catalog", crop_options)
        mandi_names = st.text_input("Mandi names (comma-separated)")
        saved = st.form_submit_button("Save district configuration")
    if saved:
        try:
            st.session_state.mp_district_config = set_mp_district_configuration(
                st.session_state.mp_district_config,
                district_name,
                selected_crops,
                mandi_names.split(","),
            )
            st.success("Saved this unverified configuration for the current session.")
        except ValueError as error:
            st.error(str(error))
    district_rows = [
        {
            "District": district,
            "Crops": ", ".join(entry["crops"]),
            "Mandis": ", ".join(entry["mandis"]),
            "Provenance": entry["provenance"],
        }
        for district, entry in st.session_state.mp_district_config["districts"].items()
    ]
    if district_rows:
        st.dataframe(
            pd.DataFrame(district_rows),
            width="stretch",
            hide_index=True,
            alt="User-entered, unverified district crop and mandi configuration",
        )
    else:
        st.info("No district configuration has been entered in this session.")


def _legacy_tabbed_main() -> None:
    st.set_page_config(page_title="KrishiMitra | Farm decisions", page_icon=":material/agriculture:", layout="wide")
    _init_state()
    st.title("KrishiMitra", icon=":material/agriculture:")
    st.caption("Farm decisions for Madhya Pradesh, with assumptions and sources in view.")
    with st.expander("About this prototype", icon=":material/info:"):
        st.write(
            "Crop assumptions and sample listings are illustrative. Mandi observations come from "
            "Dharun and include their report date. Verify prices and agronomic decisions locally."
        )
    try:
        settings = _market_settings()
    except ValueError as error:
        st.sidebar.error(f"Invalid market configuration: {error}")
        settings = MarketSettings.from_sources(environment={})
    market_config = load_market_config()
    try:
        market_snapshot = get_market_snapshot(
            settings,
            auto_refresh=False,
        )
    except (MarketCacheError, OSError, ValueError) as error:
        market_snapshot = _empty_market_snapshot(str(error))
    msp_records = load_msp_records()
    crop_data = read_csv("crop_catalog.csv").merge(
        read_csv("agronomy_profiles.csv"),
        on="crop",
        how="left",
        validate="one_to_one",
    )
    if crop_data["reference_status"].isna().any():
        raise ValueError("Every crop needs an agronomy reference row, including its provenance status.")
    mandi_data = read_csv("mandi_prices.csv")
    farm_tab, economics_tab, mandi_tab, services_tab, tools_tab = st.tabs(
        [
            ":material/agriculture: Farm plan",
            ":material/payments: Economics",
            ":material/storefront: Mandi",
            ":material/handyman: Services",
            ":material/receipt_long: Finance & tools",
        ]
    )
    with farm_tab:
        render_farm_plan(area_input=render_area_input)
    with economics_tab:
        economics_views = st.tabs(["Profit scenario", "Sell or store", "Storage"])
        with economics_views[0]:
            render_profit_tab(crop_data, market_snapshot, msp_records)
        with economics_views[1]:
            render_sell_store_tab(market_snapshot, market_config, msp_records)
        with economics_views[2]:
            render_storage_tab(read_csv("storage_facilities.csv"))
    with mandi_tab:
        market_snapshot = render_mandi_tab(
            market_snapshot,
            mandi_data,
            msp_records,
            settings,
            market_config,
        )
    with services_tab:
        service_views = st.tabs(["Crop health", "Schemes", "Machinery"])
        with service_views[0]:
            render_health_tab()
        with service_views[1]:
            render_schemes_tab(read_csv("scheme_placeholders.csv"))
        with service_views[2]:
            render_machinery_tab(read_csv("machinery_listings.csv"))
    with tools_tab:
        utility_views = st.tabs(["Farm ledger", "Units & regional"])
        with utility_views[0]:
            render_finance_tab()
        with utility_views[1]:
            render_regional_standards_tab(crop_data)
    with st.sidebar:
        st.subheader("Market data", icon=":material/cloud_sync:")
        status = market_snapshot["availability_status"]
        status_color = {
            "API_CONNECTED_DATA_AVAILABLE": "green",
            "API_CONNECTED_NO_MATCHING_DATA": "orange",
            "API_UNREACHABLE": "red",
            "API_ERROR": "red",
            "STORED_DATA_STALE": "orange",
        }.get(status, "gray")
        st.badge(status, color=status_color)
        st.caption(f"Freshness: {market_snapshot['freshness']}")
        if market_snapshot.get("error"):
            st.warning(market_snapshot["error"], title="Market data issue")
        elif market_snapshot.get("records"):
            st.caption(f"{len(market_snapshot['records'])} validated observations stored")
        else:
            st.caption("No validated mandi observations are stored yet.")
    st.caption("Prototype only · Confirm local conditions and current prices before acting.")

def main() -> None:
    st.set_page_config(
        page_title="KRASHAK | Agri intelligence",
        page_icon=":material/agriculture:",
        layout="wide",
    )
    _init_state()
    st.session_state.setdefault("krashak_language", "English")
    st.session_state.setdefault("krashak_language_code", "en")

    try:
        settings = _market_settings()
    except ValueError as error:
        st.sidebar.error(f"Invalid market configuration: {error}")
        settings = MarketSettings.from_sources(environment={})
    market_config = load_market_config()
    try:
        market_snapshot = get_market_snapshot(settings, auto_refresh=False)
    except (MarketCacheError, OSError, ValueError) as error:
        market_snapshot = _empty_market_snapshot(str(error))
    crop_data = read_csv("crop_catalog.csv").merge(
        read_csv("agronomy_profiles.csv"),
        on="crop",
        how="left",
        validate="one_to_one",
    )
    if crop_data["reference_status"].isna().any():
        raise ValueError("Every crop needs an agronomy reference row, including its provenance status.")
    st.session_state["krashak_app_context"] = {
        "market_snapshot": market_snapshot,
        "market_config": market_config,
        "msp_records": load_msp_records(),
        "crop_data": crop_data,
    }

    from krishimitra.ui.components import render_topbar
    from krishimitra.ui.i18n import LANGUAGES, tr

    language = LANGUAGES.get(st.session_state.get("krashak_language", "English"), "en")
    st.session_state["krashak_language_code"] = language
    st.logo(":material/agriculture:", size="large")
    st.html(
        "<style>.st-key-krashak_brand { background: #173F35; color: #FFFFFF; "
        "border-radius: 10px; padding: 0.75rem 1rem; margin: 0.5rem 0 1rem; }</style>"
    )
    with st.sidebar:
        with st.container(key="krashak_brand"):
            st.markdown("### :material/agriculture: KRASHAK")
            st.caption("Madhya Pradesh · Farmer decision intelligence")

    page = st.navigation(
        {
            "": [
                st.Page("app_pages/overview.py", title=tr("overview", language), icon=":material/dashboard:", help="Real-data status and quick actions."),
            ],
            "Farm intelligence": [
                st.Page("app_pages/farm_plan.py", title=tr("farm_plan", language), icon=":material/agriculture:", help="Farm inputs, crop planning, and data verification status."),
                st.Page("app_pages/crop_advisor.py", title=tr("crop_advisor", language), icon=":material/eco:", help="Rule-based crop suitability using a saved farm profile."),
            ],
            "Market intelligence": [
                st.Page("app_pages/mandi_prices.py", title=tr("mandi_prices", language), icon=":material/storefront:", help="Observed Dharun mandi prices and report dates."),
                st.Page("app_pages/mandi_arrival_predictor.py", title=tr("arrival_predictor", language), icon=":material/query_stats:", help="Observed price coverage; forecast unavailable until a model is configured."),
            ],
            "Selling decisions": [
                st.Page("app_pages/sell_store.py", title=tr("sell_store", language), icon=":material/compare:", help="Compare observed price and entered storage assumptions."),
            ],
            "Resources": [
                st.Page("app_pages/storage.py", title=tr("storage", language), icon=":material/warehouse:", help="Prototype storage directory; availability is not verified."),
                st.Page("app_pages/machinery.py", title=tr("machinery", language), icon=":material/handyman:", help="Illustrative machinery listings and request previews."),
            ],
            "Farm management": [
                st.Page("app_pages/finance.py", title=tr("finance", language), icon=":material/payments:", help="Session-only farm ledger and calculations."),
                st.Page("app_pages/schemes.py", title=tr("schemes", language), icon=":material/account_balance:", help="Scheme placeholders; eligibility is not verified."),
                st.Page("app_pages/settings.py", title=tr("settings", language), icon=":material/settings:", help="Farm profile context and preferences."),
            ],
        },
        position="sidebar",
    )
    st.session_state["krashak_language_code"] = render_topbar(page.title)

    with st.sidebar:
        st.subheader("Market status", icon=":material/cloud_sync:")
        status = market_snapshot["availability_status"]
        color = {
            "API_CONNECTED_DATA_AVAILABLE": "green",
            "API_CONNECTED_NO_MATCHING_DATA": "orange",
            "API_UNREACHABLE": "red",
            "API_ERROR": "red",
            "STORED_DATA_STALE": "orange",
        }.get(status, "gray")
        st.badge(status.replace("API_CONNECTED_", "").replace("_", " ").title(), color=color)
        st.caption(f"Freshness: {market_snapshot['freshness']}")
        if market_snapshot.get("error"):
            st.warning(market_snapshot["error"], title="Market data issue")
        elif market_snapshot.get("records"):
            st.caption(f"{len(market_snapshot['records']):,} validated observations stored")
        else:
            st.caption("No validated mandi observations are stored yet.")
        st.caption("Weather service is not connected.")
    page.run()


if __name__ == "__main__":
    main()
