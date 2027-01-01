from app import _market_settings, read_csv, render_mandi_tab
from krishimitra.modules.market_service import load_market_config
from krishimitra.modules.msp import load_msp_records
from krishimitra.ui.context import get_context
from krishimitra.ui.components import render_page_header
import streamlit as st


render_page_header(
    "Mandi prices",
    "Observed Dharun prices, report dates, market filters, source, and refresh diagnostics.",
    icon=":material/storefront:",
)
snapshot = render_mandi_tab(
    get_context().get("market_snapshot", {}),
    read_csv("mandi_prices.csv"),
    load_msp_records(),
    _market_settings(),
    load_market_config(),
)
st.session_state["krashak_market_snapshot"] = snapshot
