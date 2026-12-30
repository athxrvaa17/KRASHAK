from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from krishimitra.modules.agronomy import (
    AGRONOMY_SAMPLE_PROVENANCE,
    input_cost_breakdown,
    nutrient_requirements,
    save_district_soil_profile,
)
from krishimitra.modules.crop_recommendation import estimate_profit, recommend_crops
from krishimitra.modules.crop_health import get_guidance
from krishimitra.modules.finance import summarize_finances
from krishimitra.modules.mandi import build_demo_forecast, latest_price
from krishimitra.modules.market_service import (
    MarketCacheError,
    MarketSettings,
    get_market_snapshot,
    latest_market_quote,
    load_market_config,
)
from krishimitra.modules.market_normalizer import canonical_crop
from krishimitra.modules.msp import get_msp_reference, load_msp_records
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


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "sample"


@st.cache_data
def read_csv(name: str) -> pd.DataFrame:
    return pd.read_csv(DATA / name)


def _init_state() -> None:
    defaults = {
        "farm_area_value": 2.0,
        "farm_area_unit": "Hectare",
        "farm_soil": "Loamy",
        "farm_season": "Rabi",
        "farm_water": 450,
        "farm_district": "",
        "finance_rows": None,
        "mp_district_config": empty_mp_district_configuration(),
        "district_soil_profiles": {},
        "farm_saved_soil_profile": "Current inputs",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value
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
        "status": "error",
        "freshness": "unavailable",
        "stale": False,
        "error": message,
        "cache_ttl_seconds": 0,
        "stale_threshold_hours": 0,
    }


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
    st.subheader("1. Start with your farm")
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
    reference = get_msp_reference(crop, msp_records)
    if reference is None:
        if canonical_crop(crop) == "Garlic":
            st.caption("No verified garlic MSP reference is configured; no MSP value is inferred.")
        return
    st.caption(
        f"Official MSP reference: {money(reference['value_inr_per_quintal'])}/quintal · "
        f"{reference['season']} {reference['marketing_year']} · "
        f"notification {format_indian_date(reference['notification_date'])} · "
        f"[PIB source]({reference['source_url']})"
    )


def render_profit_tab(
    crops: pd.DataFrame,
    market_snapshot: dict,
    msp_records: list[dict],
) -> None:
    st.subheader("Transparent gross-margin simulator")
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
    quote = latest_market_quote(market_snapshot["records"], chosen)
    if quote:
        use_market_quote = st.radio(
            "Price basis",
            ["Latest official mandi modal price", "Manual price scenario"],
            horizontal=True,
            key="profit_price_basis",
        )
    else:
        use_market_quote = "Manual price scenario"
    if quote and use_market_quote == "Latest official mandi modal price":
        price = float(quote["modal_price_inr_per_quintal"])
        st.metric("Latest official market modal price (₹/quintal)", money(price))
        st.caption(
            f"{quote['market']}, {quote['district']} · "
            f"{format_indian_date(quote['date'])} · {quote['source']}"
        )
    else:
        price = st.number_input(
            "Manual expected farmgate price (₹/quintal)",
            min_value=0.0,
            value=float(crop["price_inr_per_quintal"]),
            step=100.0,
            help="The catalog starting value is illustrative; replace it with a local quote.",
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
) -> None:
    st.subheader("Official mandi market observations")
    records = market_snapshot["records"]
    if market_snapshot.get("source"):
        fetched = market_snapshot.get("fetched_at")
        fetched_label = (
            datetime.fromisoformat(fetched.replace("Z", "+00:00")).strftime(
                "%d/%m/%Y %H:%M UTC"
            )
            if fetched
            else "unknown"
        )
        st.caption(
            f"Source: {market_snapshot['source']} · fetched {fetched_label} · "
            f"cache TTL {market_snapshot['cache_ttl_seconds']} seconds · "
            "prices shown as ₹/quintal"
        )
    if market_snapshot.get("stale"):
        st.warning(
            f"Market data or its latest observation is stale (threshold: "
            f"{market_snapshot['stale_threshold_hours']:g} hours)."
        )
    if market_snapshot.get("error"):
        st.warning(market_snapshot["error"])

    if records:
        crops = sorted({row["crop"] for row in records})
        crop = st.selectbox("Commodity", crops, key="mandi_official_crop")
        districts = sorted(
            {row["district"] for row in records if row["crop"] == crop}
        )
        district = st.selectbox("District", districts, key="mandi_official_district")
        filtered = [
            row
            for row in records
            if row["crop"] == crop and row["district"] == district
        ]
        markets = sorted({row["market"] for row in filtered})
        market = st.selectbox("Market", markets, key="mandi_official_market")
        filtered = [row for row in filtered if row["market"] == market]
        series_names = sorted(
            {
                f"{row.get('variety') or 'All varieties'} / {row.get('grade') or 'All grades'}"
                for row in filtered
            }
        )
        selected_series = st.selectbox(
            "Variety / grade",
            series_names,
            key="mandi_official_series",
        )
        selected_variety, selected_grade = selected_series.split(" / ", 1)
        filtered = [
            row
            for row in filtered
            if (row.get("variety") or "All varieties") == selected_variety
            and (row.get("grade") or "All grades") == selected_grade
        ]
        latest = max(filtered, key=lambda row: row["date"])
        st.metric(
            "Latest official modal price (₹/quintal)",
            money(latest["modal_price_inr_per_quintal"]),
        )
        st.caption(
            f"{latest['market']}, {latest['district']} · "
            f"{format_indian_date(latest['date'])} · {latest['source']}"
        )
        _render_msp_reference(crop, msp_records)
        history = pd.DataFrame(filtered).sort_values("date")
        history["date"] = pd.to_datetime(history["date"])
        st.line_chart(
            history.set_index("date")["modal_price_inr_per_quintal"],
            y_label="₹ / quintal",
            alt=f"Official provider modal prices for {crop} at {market}",
        )
        table = history[
            [
                "date",
                "min_price_inr_per_quintal",
                "modal_price_inr_per_quintal",
                "max_price_inr_per_quintal",
                "price_unit",
            ]
        ].copy()
        table["date"] = table["date"].map(format_indian_date)
        st.dataframe(
            display_indian_dataframe(table),
            width="stretch",
            hide_index=True,
            alt=f"Provider-sourced {crop} prices for {market}",
        )
        if market_snapshot.get("stats"):
            stats = market_snapshot["stats"]
            st.caption(
                f"Refresh normalization: {stats['valid_count']} accepted, "
                f"{stats['duplicate_count']} duplicates removed, "
                f"{stats['invalid_count']} invalid/out-of-scope rows skipped."
            )
    else:
        st.info(
            market_snapshot.get("error")
            or "No official market observations are cached. Configure a provider key and refresh."
        )

    if st.checkbox(
        "Show illustrative demo history (separate from official data)",
        value=False,
        key="show_demo_mandi_history",
    ):
        st.subheader("Illustrative demo history — not market data")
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
            forecast = build_demo_forecast(demo_filtered.to_dict("records"), days=7)
            with st.expander("Illustrative baseline (not a forecast)"):
                forecast_table = pd.DataFrame(forecast)
                forecast_table["date"] = forecast_table["date"].map(format_indian_date)
                st.dataframe(
                    display_indian_dataframe(forecast_table),
                    width="stretch",
                    hide_index=True,
                    alt="Illustrative recent-mean baseline prices by date",
                )
                st.caption(
                    "Repeats the recent seven-observation mean; it has no predictive validation."
                )
            st.caption("These sample observations are fabricated for demonstration.")


def render_sell_store_tab(
    market_snapshot: dict,
    market_config: dict,
    msp_records: list[dict],
) -> None:
    st.subheader("Sell now or store?")
    records = market_snapshot["records"]
    crop_options = sorted({row["crop"] for row in records})
    if not crop_options:
        crop_options = [item["name"] for item in market_config["commodities"]]
    crop = st.selectbox("Crop", crop_options, key="sell_crop")
    quote = latest_market_quote(records, crop)
    if quote:
        price_basis = st.radio(
            "Current price basis",
            ["Latest official mandi modal price", "Manual quote"],
            horizontal=True,
            key="sell_price_basis",
        )
    else:
        price_basis = "Manual quote"
        st.info(
            "No official quote is available for this crop. Enter a current local quote; "
            "no demo price is substituted."
        )
    if quote and price_basis == "Latest official mandi modal price":
        current = float(quote["modal_price_inr_per_quintal"])
        st.metric("Current official modal price (₹/quintal)", money(current))
        st.caption(
            f"{quote['market']}, {quote['district']} · "
            f"{format_indian_date(quote['date'])} · {quote['source']}"
        )
    else:
        current = st.number_input(
            "Current local quote (₹/quintal)",
            min_value=0.0,
            value=0.0,
            step=25.0,
            help="Enter the price you have checked locally; zero means no quote entered.",
        )
    _render_msp_reference(crop, msp_records)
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
        "Your possible future price (₹/quintal)",
        min_value=0.0,
        value=float(round(current * 1.05, 2)),
        step=25.0,
    )
    storage_cost = st.number_input("Storage cost (₹/quintal/day)", min_value=0.0, value=0.5, step=0.1)
    loss_pct = st.slider("Estimated quality/weight loss (%)", 0, 30, 3)
    quantity_quintals = convert_weight(quantity, quantity_unit, "Quintal")
    result = compare_sell_or_store(
        quantity_quintals=quantity_quintals,
        current_price=current,
        future_price=future_price,
        storage_days=days,
        storage_cost_per_quintal_day=storage_cost,
        loss_fraction=loss_pct / 100,
    )
    left, right = st.columns(2)
    left.metric("Sell now (gross)", money(result["sell_now"]))
    right.metric("Store scenario (net)", money(result["store_net"]))
    st.info(f"On these assumptions: **{result['recommendation']}** (difference {money(abs(result['difference']))}).")
    st.caption(
        "Scenario comparison only; prices are not forecasts and exclude transport, handling, "
        "financing, price risk and actual facility charges."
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
    st.subheader("Crop-health symptom guide")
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
    st.subheader("Schemes & insurance — verification checklist")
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
    st.subheader("Machinery listings & request preview")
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
    st.subheader("Farm cash-flow snapshot")
    st.caption("Sample transactions are illustrative. New entries stay in this browser session only.")
    with st.form("finance_entry"):
        col1, col2, col3 = st.columns(3)
        label = col1.text_input("Description", placeholder="e.g., Seed purchase")
        category = col2.selectbox("Category", ["Crop sales", "Inputs", "Labor", "Transport", "Other"])
        amount = col3.number_input("Amount (₹)", min_value=1.0, value=1000.0, step=100.0)
        kind = st.radio("Entry type", ["Income", "Expense"], horizontal=True)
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
    st.subheader("Units, Indian formats & agricultural terminology")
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


def main() -> None:
    st.set_page_config(page_title="KrishiMitra | Farm decisions", page_icon="🌱", layout="wide")
    _init_state()
    st.markdown(
        """
        <style>
        .stApp { background: linear-gradient(180deg, #f3f8f0 0, #ffffff 330px); }
        .block-container { max-width: 1240px; padding-top: 2rem; }
        .hero { padding: 1.6rem 1.8rem; border-radius: 20px; color: #f7fff3;
                background: linear-gradient(120deg, #163b2a, #2f7650); margin-bottom: 1rem; }
        .hero h1 { margin: 0; font-size: 2.15rem; }
        .hero p { margin: .5rem 0 0; opacity: .9; }
        div[data-testid="stMetric"] { background: #f6faf4; border: 1px solid #e2ecdf;
          padding: 12px 16px; border-radius: 14px; }
        div[data-testid="stTabs"] button { font-weight: 600; }
        </style>
        <div class="hero">
          <h1>🌱 KrishiMitra</h1>
          <p>Clearer farm decisions, one step at a time · Transparent demo assumptions and sourced market data</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.info(
        "Catalog yields, costs, facilities, machinery and ledger examples are illustrative. "
        "Official mandi prices are shown separately with provider and fetch-time labels when configured."
    )
    try:
        settings = _market_settings()
    except ValueError as error:
        st.sidebar.error(f"Invalid market configuration: {error}")
        settings = MarketSettings.from_sources(
            environment={"MARKET_DATA_PROVIDER": "offline"}
        )
    market_config = load_market_config()
    with st.sidebar:
        st.subheader("Official market data")
        refresh_market_data = st.button(
            "Refresh official market prices",
            help="Fetch provider data now; a failed sync keeps the last successful dataset.",
        )
    try:
        market_snapshot = get_market_snapshot(
            settings,
            force_refresh=refresh_market_data,
        )
    except (MarketCacheError, OSError, ValueError) as error:
        market_snapshot = _empty_market_snapshot(str(error))
    if market_snapshot.get("source"):
        status_label = (
            f"{market_snapshot['source']} · {market_snapshot['freshness']} cache"
        )
        st.sidebar.caption(status_label)
    if market_snapshot.get("error"):
        st.sidebar.warning(market_snapshot["error"])
    elif market_snapshot.get("source"):
        st.sidebar.success(
            f"{len(market_snapshot['records'])} normalized official observations available."
        )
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
    tabs = st.tabs([
        "Crop & farm", "Profit simulator", "Mandi prices", "Sell or store",
        "Storage", "Crop health", "Schemes", "Machinery", "Finance",
        "Units & regional",
    ])
    with tabs[0]:
        render_crop_tab(crop_data)
    with tabs[1]:
        render_profit_tab(crop_data, market_snapshot, msp_records)
    with tabs[2]:
        render_mandi_tab(market_snapshot, mandi_data, msp_records)
    with tabs[3]:
        render_sell_store_tab(market_snapshot, market_config, msp_records)
    with tabs[4]:
        render_storage_tab(read_csv("storage_facilities.csv"))
    with tabs[5]:
        render_health_tab()
    with tabs[6]:
        render_schemes_tab(read_csv("scheme_placeholders.csv"))
    with tabs[7]:
        render_machinery_tab(read_csv("machinery_listings.csv"))
    with tabs[8]:
        render_finance_tab()
    with tabs[9]:
        render_regional_standards_tab(crop_data)
    st.divider()
    st.caption("Prototype only · Validate agronomic and commercial decisions with trusted local experts.")


if __name__ == "__main__":
    main()
