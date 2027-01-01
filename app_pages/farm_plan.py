import streamlit as st

from app import render_area_input
from krishimitra.modules.farm_plan_ui import render_farm_plan

from krishimitra.ui.components import render_page_header


render_page_header(
    "Farm plan",
    "Build a farm profile and review crop, water, nutrient, and calendar data with verification status.",
    icon=":material/agriculture:",
)
render_farm_plan(area_input=render_area_input)
