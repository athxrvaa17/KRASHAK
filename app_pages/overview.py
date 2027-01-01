from __future__ import annotations

import pandas as pd
import streamlit as st

from krishimitra.ui.components import render_page_header
from krishimitra.ui.context import get_context
from krishimitra.ui.i18n import tr
from app import _format_market_timestamp


context = get_context()
language = st.session_state.get("krashak_language_code", "en")
render_page_header(tr("overview", language), tr("welcome", language), icon=":material/dashboard:")

snapshot = context.get("market_snapshot", {})
records = snapshot.get("records", [])
latest_date = snapshot.get("latest_observation_date")
status = snapshot.get("availability_status", "NOT_CHECKED")
district = st.session_state.get("farm_district")
if not district or district == "Select district":
    st.info(tr("profile_missing", language))
else:
    st.caption(f"Farm context · {district}, Madhya Pradesh")

metric_columns = st.columns(3)
metric_columns[0].metric(
    "Mandi data status",
    status.replace("API_CONNECTED_", "").replace("_", " ").title(),
    border=True,
    height="stretch",
)
metric_columns[1].metric(
    "Latest report date",
    latest_date or "Unavailable",
    border=True,
    height="stretch",
)
metric_columns[2].metric(
    "Stored price records",
    f"{len(records):,}" if records else "Unavailable",
    border=True,
    height="stretch",
)
st.caption(
    f"Source: {snapshot.get('source', 'Dharun India API')} · "
    f"Fetched: {_format_market_timestamp(snapshot.get('fetched_at'))}"
)

st.subheader("Quick actions")
with st.container(horizontal=True, gap="small"):
    st.page_link("app_pages/farm_plan.py", label="Create farm plan", icon=":material/agriculture:")
    st.page_link("app_pages/mandi_prices.py", label="Check mandi prices", icon=":material/storefront:")
    st.page_link("app_pages/sell_store.py", label="Compare sell vs store", icon=":material/compare:")
    st.page_link("app_pages/farm_plan.py", label="Calculate farm profit", icon=":material/payments:")

st.subheader("Market intelligence")
if not records:
    st.info(tr("market_unavailable", language))
else:
    crop_set = {str(row.get("crop", "")) for row in records if row.get("crop")}
    preferred = ["Soybean", "Wheat", "Gram", "Garlic", "Cotton", "Red Chilli"]
    crops = [crop for crop in preferred if crop in crop_set] + sorted(crop_set.difference(preferred))
    districts = sorted({str(row.get("district", "")) for row in records if row.get("district")})
    crop_col, district_col = st.columns(2)
    preferred_index = crops.index("Soybean") if "Soybean" in crops else 0
    selected_crop = crop_col.selectbox(
        "Commodity", crops, index=preferred_index, key="overview_market_crop"
    )
    selected_district = district_col.selectbox(
        "District", ["All reporting districts", *districts], key="overview_market_district"
    )
    filtered = [
        row for row in records
        if row.get("crop") == selected_crop
        and (selected_district == "All reporting districts" or row.get("district") == selected_district)
        and row.get("arrival_date")
        and row.get("modal_price_inr_per_quintal") is not None
    ]
    if filtered:
        trend = pd.DataFrame(filtered)
        trend["arrival_date"] = pd.to_datetime(trend["arrival_date"], errors="coerce")
        trend["modal_price_inr_per_quintal"] = pd.to_numeric(
            trend["modal_price_inr_per_quintal"], errors="coerce"
        )
        trend = (
            trend.dropna(subset=["arrival_date", "modal_price_inr_per_quintal"])
            .groupby("arrival_date", as_index=False)["modal_price_inr_per_quintal"]
            .mean().sort_values("arrival_date").tail(45)
        )
        if len(trend) > 1:
            st.echarts_chart(
                {
                    "tooltip": {"trigger": "axis"},
                    "dataset": {"source": trend},
                    "xAxis": {"type": "time", "name": "Report date"},
                    "yAxis": {"type": "value", "name": "₹/quintal"},
                    "series": [{
                        "type": "line", "showSymbol": False,
                        "encode": {"x": "arrival_date", "y": "modal_price_inr_per_quintal"},
                    }],
                },
                alt=f"Observed average mandi modal price for {selected_crop}; not a forecast",
            )
            st.caption("Average modal price across reporting mandis by report date · observed records only · ₹/quintal.")
        else:
            st.info("Only one report date is available for this selection; no trend line is shown.")
    else:
        st.info("No stored observations match this commodity and district selection.")

st.subheader("Other data")
st.caption(tr("weather_unavailable", language))
st.caption(tr("no_activity", language))
st.caption("Farm finance values remain user-entered or demo examples; no bank or revenue feed is connected.")
