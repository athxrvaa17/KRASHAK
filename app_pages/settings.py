import streamlit as st

from app import render_regional_standards_tab
from krishimitra.ui.components import render_page_header
from krishimitra.ui.context import get_context


render_page_header(
    "Farm profile & settings",
    "Review session-scoped farm profiles and app preferences.",
    icon=":material/settings:",
)
st.subheader("Appearance")
theme_type = getattr(getattr(st.context, "theme", None), "type", None)
if theme_type:
    st.info(
        f"Active theme: {theme_type.title()}",
        icon=":material/dark_mode:" if theme_type == "dark" else ":material/light_mode:",
    )
st.caption(
    "Use the Streamlit menu → Settings → Theme to switch appearances. "
    "Streamlit saves the preference for this browser."
)
st.subheader("Language")
st.write(
    "Navigation and overview labels support English and Hindi. "
    "The same language selector is available in the top bar."
)
st.subheader("Farm profile")
profiles = st.session_state.get("farm_profiles", {})
if profiles:
    rows = [
        {
            "District": profile.get("district", "Not set"),
            "Village": profile.get("village") or "Not set",
            "Area (ha)": profile.get("area_hectares"),
            "Season": profile.get("season", "Not set"),
            "Updated": profile.get("updated_at", "Current session"),
        }
        for profile in profiles.values()
    ]
    st.dataframe(rows, hide_index=True, alt="Permanently stored local Farm Plan profiles")
else:
    st.info("No saved farm profiles in this session.")
st.caption(
    "Farm Plan profiles are persisted in the local SQLite database at "
    "`data/farm_profiles.sqlite3`. This prototype has no authentication."
)
if st.toggle("Open units & regional references", key="settings_show_regional_references"):
    render_regional_standards_tab(get_context()["crop_data"])
