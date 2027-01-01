from __future__ import annotations

import pandas as pd
import streamlit as st

from krishimitra.ui.components import render_page_header
from krishimitra.ui.context import get_context
from krishimitra.ui.i18n import tr


language = st.session_state.get("krashak_language_code", "en")
snapshot = get_context().get("market_snapshot", {})
render_page_header(
    "Mandi arrival predictor",
    "Observed price history is available; no arrival-quantity series or prediction model is configured.",
    icon=":material/query_stats:",
)
st.info(tr("prediction_unavailable", language))
records = snapshot.get("records", [])
if not records:
    st.info("No stored observations are available for a historical view.")
else:
    frame = pd.DataFrame(records)
    frame["arrival_date"] = pd.to_datetime(frame["arrival_date"], errors="coerce")
    coverage_columns = st.columns(3)
    coverage_columns[0].metric("Stored price observations", f"{len(frame):,}", border=True)
    coverage_columns[1].metric(
        "First report date",
        frame["arrival_date"].min().date().isoformat() if frame["arrival_date"].notna().any() else "Unavailable",
        border=True,
    )
    coverage_columns[2].metric(
        "Latest report date",
        frame["arrival_date"].max().date().isoformat() if frame["arrival_date"].notna().any() else "Unavailable",
        border=True,
    )
    st.caption(
        f"Source: {snapshot.get('source', 'Dharun India API')} · "
        f"Fetched: {snapshot.get('fetched_at') or 'not recorded'} · Price rows, not arrival-quantity observations."
    )
    crops = sorted(frame["crop"].dropna().astype(str).unique().tolist())
    if crops:
        crop = st.selectbox("Commodity", crops, key="arrival_observed_crop")
        selected = frame[frame["crop"] == crop].copy()
        selected["modal_price_inr_per_quintal"] = pd.to_numeric(selected["modal_price_inr_per_quintal"], errors="coerce")
        trend = (
            selected.dropna(subset=["arrival_date", "modal_price_inr_per_quintal"])
            .groupby("arrival_date", as_index=False)["modal_price_inr_per_quintal"]
            .mean().sort_values("arrival_date")
        )
        if len(trend) > 1:
            st.echarts_chart(
                {
                    "tooltip": {"trigger": "axis"},
                    "dataset": {"source": trend},
                    "xAxis": {"type": "time", "name": "Report date"},
                    "yAxis": {"type": "value", "name": "Observed ₹/quintal"},
                    "series": [{"type": "line", "showSymbol": False,
                                "encode": {"x": "arrival_date", "y": "modal_price_inr_per_quintal"}}],
                },
                alt=f"Observed average mandi modal price history for {crop}; not an arrival prediction",
            )
        st.caption("These are observed modal prices. No arrival quantities, forecast values, or model metrics are available.")
