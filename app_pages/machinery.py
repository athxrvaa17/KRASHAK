from app import read_csv, render_machinery_tab
import streamlit as st
from krishimitra.ui.components import render_page_header


render_page_header(
    "Farm machinery",
    "Search the illustrative directory and preview a request. The prototype does not reserve machinery.",
    icon=":material/handyman:",
)
render_machinery_tab(read_csv("machinery_listings.csv"))
