from __future__ import annotations


_GUIDANCE = {
    "yellowing": (
        "Leaf color change",
        "Note which leaves are affected and when it started; check recent rainfall, drainage and watering. "
        "Photograph the plant and ask a local agriculture expert to assess it.",
    ),
    "spots": (
        "Leaf marks",
        "Photograph both sides of affected leaves and note whether marks are spreading. "
        "Avoid handling or moving potentially affected plant material between fields; seek local expert advice.",
    ),
    "wilting": (
        "Wilting or drooping",
        "Check soil moisture and drainage at more than one point in the field. Note the time of day and recent weather, "
        "then consult a local agriculture expert if the condition persists or spreads.",
    ),
    "general": (
        "More information needed",
        "Record crop and growth stage, when symptoms began, affected area, recent weather and a clear photo. "
        "Ask a qualified local agriculture officer/KVK for diagnosis.",
    ),
}


def get_guidance(symptoms: str) -> dict[str, str]:
    """Return conservative observation steps; never diagnose or prescribe."""
    text = symptoms.casefold()
    if "yellow" in text or "pale" in text:
        topic, next_steps = _GUIDANCE["yellowing"]
    elif "spot" in text or "mark" in text:
        topic, next_steps = _GUIDANCE["spots"]
    elif "wilt" in text or "droop" in text:
        topic, next_steps = _GUIDANCE["wilting"]
    else:
        topic, next_steps = _GUIDANCE["general"]
    return {"topic": topic, "next_steps": next_steps}
