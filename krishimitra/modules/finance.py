from __future__ import annotations

from typing import Any


def summarize_finances(rows: list[dict[str, Any]]) -> dict[str, float]:
    income = sum(
        float(row.get("amount_inr", 0))
        for row in rows
        if str(row.get("type", "")).casefold() == "income"
    )
    expenses = sum(
        float(row.get("amount_inr", 0))
        for row in rows
        if str(row.get("type", "")).casefold() == "expense"
    )
    return {"income": income, "expenses": expenses, "net": income - expenses}
