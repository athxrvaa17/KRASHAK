from __future__ import annotations


def compare_sell_or_store(
    *,
    quantity_quintals: float,
    current_price: float,
    future_price: float,
    storage_days: int,
    storage_cost_per_quintal_day: float,
    loss_fraction: float,
) -> dict[str, float | str]:
    if quantity_quintals < 0 or current_price < 0 or future_price < 0:
        raise ValueError("Quantity and prices cannot be negative.")
    if storage_days < 0 or storage_cost_per_quintal_day < 0:
        raise ValueError("Storage period and cost cannot be negative.")
    if not 0 <= loss_fraction <= 1:
        raise ValueError("Loss fraction must be between 0 and 1.")
    sell_now = quantity_quintals * current_price
    stored_quantity = quantity_quintals * (1 - loss_fraction)
    storage_net = stored_quantity * future_price - quantity_quintals * storage_cost_per_quintal_day * storage_days
    difference = storage_net - sell_now
    recommendation = "Store scenario is higher" if difference > 0 else "Sell-now scenario is higher" if difference < 0 else "Scenarios are equal"
    return {
        "sell_now": sell_now,
        "store_net": storage_net,
        "difference": difference,
        "recommendation": recommendation,
    }
