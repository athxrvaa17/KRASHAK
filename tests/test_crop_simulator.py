from krishimitra.modules.crop_simulator import (
    calculate_scenario,
    compare_scenarios,
    predicted_yield,
    record_yield_tracking,
)


def _crop():
    return {
        "expected_yield_metric_tonnes_per_hectare": 3,
        "water_need_mm": 500,
        "cost_per_ha": 48000,
        "seed_cost_inr_per_ha": 3500,
        "fertilizer_cost_inr_per_ha": 12000,
        "pesticide_cost_inr_per_ha": 4500,
        "labour_cost_inr_per_ha": 14000,
        "irrigation_cost_inr_per_ha": 4000,
    }


def test_scenario_costs_keep_itemized_costs_within_all_in_cost():
    result = calculate_scenario(_crop(), area_ha=2, price_per_quintal=2500)

    assert result["production_quintals"] == 60
    assert result["cost"] == 96000
    assert result["costs"]["Labour"] == 28000
    assert result["gross_margin"] == 54000


def test_scenarios_are_ordered_and_water_reduces_predicted_yield():
    results = compare_scenarios(_crop(), area_ha=1, price_per_quintal=2500)
    assert [row["scenario"] for row in results] == ["Worst", "Average", "Best"]
    assert results[0]["gross_margin"] < results[1]["gross_margin"] < results[2]["gross_margin"]
    assert predicted_yield(_crop(), area_ha=1, water_available_mm=250)["water_factor"] == 0.5


def test_yield_tracking_appends_a_numeric_variance_record():
    rows = record_yield_tracking(
        [], crop="Wheat", season="Rabi", area_ha=2,
        estimated_yield_quintals=60, actual_yield_quintals=55,
    )
    assert rows == [{
        "crop": "Wheat", "season": "Rabi", "area_ha": 2.0,
        "estimated_yield_quintals": 60.0, "actual_yield_quintals": 55.0,
    }]
