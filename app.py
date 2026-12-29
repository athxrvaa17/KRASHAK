from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from krishimitra.modules.crop_recommendation import estimate_profit, recommend_crops
from krishimitra.modules.crop_health import get_guidance
from krishimitra.modules.finance import summarize_finances
from krishimitra.modules.mandi import build_demo_forecast, latest_price
from krishimitra.modules.machinery import filter_machinery
from krishimitra.modules.sell_or_store import compare_sell_or_store
from krishimitra.modules.storage import search_storage
from krishimitra.modules.units import (
    AREA_UNITS,
    WEIGHT_UNITS,
    LocalAreaConversion,
    area_to_hectares,
    convert_weight,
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
        "farm_district": "Jaipur",
        "finance_rows": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value
    if st.session_state.finance_rows is None:
        st.session_state.finance_rows = read_csv("finance_transactions.csv").to_dict("records")


def money(value: float) -> str:
    return f"₹{value:,.0f}"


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
    st.caption("Illustrative demo profile — change the values to explore the recommendations.")
    left, right = st.columns(2)
    with left:
        st.selectbox("Soil type", ["Loamy", "Clay", "Sandy"], key="farm_soil")
        st.selectbox("Growing season", ["Kharif", "Rabi", "Zaid"], key="farm_season")
    with right:
        area_ha = render_area_input(
            "Farm area",
            key_prefix="farm_area",
            default_value=2.0,
        )
        st.number_input("Available seasonal water (mm)", min_value=0, max_value=2000, step=25, key="farm_water")
    if area_ha is None:
        return
    st.caption(f"Farm area normalized for calculations: {area_ha:.3f} hectares.")

    ranked = recommend_crops(
        crops.to_dict("records"),
        soil=st.session_state.farm_soil,
        season=st.session_state.farm_season,
        water_mm=int(st.session_state.farm_water),
    )
    st.subheader("Crop recommendation")
    if not ranked:
        st.info("No crop profiles are available yet. Add verified local crop data to continue.")
        return
    for crop in ranked[:3]:
        st.markdown(
            f"**{crop['crop']}** · {crop['score']}/3 match  \n"
            f"{' · '.join(crop['reasons'])}"
        )
    st.caption("Rule-based fit only; validate locally with an agricultural expert before planting.")


def render_profit_tab(crops: pd.DataFrame) -> None:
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
    price = st.number_input(
        "Expected farmgate price (₹/quintal)",
        min_value=0.0,
        value=float(crop["price_inr_per_quintal"]),
        step=100.0,
    )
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
    st.caption(
        f"Formula: {area:g} ha × {yield_metric_tonnes_per_ha:g} metric tonnes/ha × "
        f"{yield_factor}% yield × 10 quintals/metric tonne × {money(price)}/quintal − "
        f"{money(estimate['cost'])} estimated costs. "
        "Excludes finance, labor variation, taxes, transport and price uncertainty."
    )


def render_mandi_tab(mandi: pd.DataFrame) -> None:
    st.subheader("Mandi price history & simple baseline")
    if mandi.empty:
        st.info("No sample price observations are available.")
        return
    crop = st.selectbox("Crop", sorted(mandi["crop"].unique()))
    filtered = mandi[mandi["crop"] == crop].copy()
    filtered["date"] = pd.to_datetime(filtered["date"])
    latest = latest_price(filtered.to_dict("records"))
    st.metric(
        "Latest sample modal price (₹/quintal)",
        money(latest),
        help="₹/quintal is the primary mandi price unit. Historical example only; not a live quote.",
    )
    st.line_chart(filtered.set_index("date")["modal_price_inr_per_quintal"], y_label="₹ / quintal")
    forecast = build_demo_forecast(filtered.to_dict("records"), days=7)
    with st.expander("See the illustrative 7-day baseline"):
        st.dataframe(pd.DataFrame(forecast), width="stretch", hide_index=True)
        st.caption("Baseline repeats the recent 7-observation mean. It is not a trained forecast and has no accuracy claim.")
    st.caption("All observations are fabricated for demonstration. Check your local mandi for current prices.")


def render_sell_store_tab(mandi: pd.DataFrame) -> None:
    st.subheader("Sell now or store?")
    crop_options = sorted(mandi["crop"].unique()) if not mandi.empty else []
    if not crop_options:
        st.info("Price data is needed before comparing scenarios.")
        return
    crop = st.selectbox("Crop", crop_options, key="sell_crop")
    current = latest_price(mandi[mandi["crop"] == crop].to_dict("records"))
    quantity_unit = st.selectbox("Weight unit", WEIGHT_UNITS, index=1)
    quantity = st.number_input(
        f"Quantity ({quantity_unit.lower()})",
        min_value=0.1,
        max_value=100000.0,
        value=20.0,
        step=1.0,
    )
    days = st.slider("Storage period (days)", 1, 90, 20)
    future_price = st.number_input("Your possible future price (₹/quintal)", min_value=0.0, value=float(round(current * 1.05, 2)), step=25.0)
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
    st.caption("Scenario comparison only; excludes transport, handling, financing, price risk and actual facility charges.")


def render_storage_tab(warehouses: pd.DataFrame) -> None:
    st.subheader("Storage directory")
    st.caption("Illustrative listings only. Availability, rates and facility details have not been verified.")
    districts = ["All"] + sorted(warehouses["district"].unique().tolist())
    district = st.selectbox("District", districts)
    crop = st.selectbox("Storage for", ["Any", "Wheat", "Tomato", "Chickpea"])
    max_rate = st.slider("Maximum listed rate (₹/quintal/month)", 0, 500, 200, 10)
    results = search_storage(warehouses.to_dict("records"), district=district, crop=crop, max_rate=max_rate)
    if results:
        st.dataframe(pd.DataFrame(results), width="stretch", hide_index=True)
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
        st.dataframe(filtered, width="stretch", hide_index=True)
    st.markdown(
        "Before applying, verify the current program, dates, documents and eligibility directly with "
        "the relevant government department or its official portal. Never pay an intermediary based on this demo."
    )


def render_machinery_tab(machinery: pd.DataFrame) -> None:
    st.subheader("Machinery listings & request preview")
    st.caption("Listings and rates are illustrative. Submitting the form does not contact a provider or reserve equipment.")
    district = st.selectbox("Service district", sorted(machinery["district"].unique()), key="machine_district")
    filtered = filter_machinery(machinery.to_dict("records"), district=district)
    st.dataframe(pd.DataFrame(filtered), width="stretch", hide_index=True)
    with st.form("machinery_request"):
        selected = st.selectbox("Equipment of interest", [item["machine"] for item in filtered] or ["No listings"])
        requested_date = st.date_input("Preferred date", value=date.today())
        submitted = st.form_submit_button("Preview request")
    if submitted:
        if not filtered or selected == "No listings":
            st.info("There are no sample listings for this district.")
        else:
            st.success(f"Demo preview only: {selected} requested for {requested_date.isoformat()}. No booking was made.")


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
        st.dataframe(rows, width="stretch", hide_index=True)
    else:
        st.info("No transactions yet. Add an entry or load the sample ledger.")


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
          <p>Clearer farm decisions, one step at a time · Hackathon MVP · Sample data throughout</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.info("DEMO MODE: all prices, yields, costs, facilities, machinery and ledger entries are illustrative—not live or verified.")
    crop_data = read_csv("crop_catalog.csv")
    mandi_data = read_csv("mandi_prices.csv")
    tabs = st.tabs([
        "Crop & farm", "Profit simulator", "Mandi prices", "Sell or store",
        "Storage", "Crop health", "Schemes", "Machinery", "Finance",
    ])
    with tabs[0]:
        render_crop_tab(crop_data)
    with tabs[1]:
        render_profit_tab(crop_data)
    with tabs[2]:
        render_mandi_tab(mandi_data)
    with tabs[3]:
        render_sell_store_tab(mandi_data)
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
    st.divider()
    st.caption("Prototype only · Validate agronomic and commercial decisions with trusted local experts.")


if __name__ == "__main__":
    main()
