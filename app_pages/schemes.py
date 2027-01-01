from app import read_csv, render_schemes_tab
import streamlit as st
from krishimitra.ui.components import render_page_header


render_page_header(
    "Government schemes and insurance",
    "Current rows are placeholders. Eligibility, deadlines, approvals, and applications are not verified.",
    icon=":material/account_balance:",
)
render_schemes_tab(read_csv("scheme_placeholders.csv"))
