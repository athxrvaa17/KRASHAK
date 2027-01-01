from app import render_sell_store_tab
from krishimitra.modules.market_service import load_market_config
from krishimitra.modules.msp import load_msp_records
from krishimitra.ui.context import get_context
from krishimitra.ui.components import render_page_header
import streamlit as st


render_page_header(
    "Sell vs store",
    "Compare current observed mandi prices with entered storage assumptions.",
    icon=":material/compare:",
)
render_sell_store_tab(get_context().get("market_snapshot", {}), load_market_config(), load_msp_records())
