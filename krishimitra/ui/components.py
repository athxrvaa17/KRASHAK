from __future__ import annotations

import streamlit as st

from krishimitra.ui.i18n import LANGUAGES, tr


def render_page_header(title: str, description: str, *, icon: str) -> None:
    st.header(title, icon=icon)
    if description:
        st.caption(description)


def render_topbar(page_title: str, *, language_key: str = "krashak_language") -> str:
    language_name = st.session_state.get(language_key, "English")
    language = LANGUAGES.get(language_name, "en")
    with st.container(key="krashak_topbar"):
        left, controls = st.columns([5, 2], vertical_alignment="center")
        with left:
            st.markdown(f"**KRASHAK**  /  {page_title}")
            district = st.session_state.get("farm_district")
            if district and district != "Select district":
                st.caption(f":material/location_on: {district} · Madhya Pradesh")
        with controls:
            theme_type = getattr(getattr(st.context, "theme", None), "type", None)
            if theme_type:
                st.caption(
                    f":material/{'dark_mode' if theme_type == 'dark' else 'light_mode'}: "
                    f"{theme_type.title()} theme"
                )
            st.selectbox(
                "Language",
                list(LANGUAGES),
                key=language_key,
                label_visibility="collapsed",
                bind="query-params",
            )
    return LANGUAGES.get(st.session_state.get(language_key, "English"), "en")


def status_card(label: str, value: str, detail: str, *, icon: str) -> None:
    with st.card(label, icon=icon, height="stretch"):
        st.markdown(f"### {value}")
        if detail:
            st.caption(detail)


def availability_badge(status: str, *, title: str = "Data status") -> None:
    color = {
        "verified": "green",
        "fresh": "green",
        "pending": "orange",
        "stale": "orange",
        "unavailable": "gray",
        "error": "red",
    }.get(status.casefold(), "gray")
    st.badge(f"{title}: {status}", color=color)

