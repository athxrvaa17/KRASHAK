from app import render_finance_tab
import streamlit as st
from krishimitra.ui.components import render_page_header


render_page_header(
    "Financial dashboard",
    "Session-only ledger with sample and farmer-entered demo transactions.",
    icon=":material/payments:",
)
render_finance_tab()
