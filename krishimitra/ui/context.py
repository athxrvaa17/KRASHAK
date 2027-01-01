from __future__ import annotations

from typing import Any

import streamlit as st


def get_context() -> dict[str, Any]:
    context = st.session_state.get("krashak_app_context")
    return context if isinstance(context, dict) else {}
