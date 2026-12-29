from __future__ import annotations

from typing import Any


def filter_machinery(listings: list[dict[str, Any]], *, district: str) -> list[dict[str, Any]]:
    return [item for item in listings if str(item.get("district", "")).casefold() == district.casefold()]
