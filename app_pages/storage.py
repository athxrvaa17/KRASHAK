from app import read_csv, render_storage_tab
import streamlit as st
from krishimitra.ui.components import render_page_header


render_page_header(
    "Warehouse and storage",
    "Browse the prototype directory. Listings and availability are not independently verified.",
    icon=":material/warehouse:",
)
render_storage_tab(read_csv("storage_facilities.csv"))
