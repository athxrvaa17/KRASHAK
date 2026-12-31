import pytest

from app import (
    ALL_AVAILABLE_CROPS,
    _mandi_crop_selection_for_options,
    _market_status_message,
)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (
            "API_CONNECTED_DATA_AVAILABLE",
            "Dharun is connected and returned valid configured-crop records for the latest day.",
        ),
        (
            "API_CONNECTED_NO_MATCHING_DATA",
            "This is a data-coverage gap, not an API outage.",
        ),
        (
            "API_UNREACHABLE",
            "Dharun could not be reached.",
        ),
        (
            "API_ERROR",
            "Dharun returned an API or response error.",
        ),
        (
            "STORED_DATA_STALE",
            "The stored mandi observations are stale.",
        ),
    ],
)
def test_dashboard_explains_each_market_availability_status(status, expected):
    assert expected in _market_status_message(status)


def test_district_change_clears_crop_when_it_is_not_available_in_new_district():
    selected_crop = _mandi_crop_selection_for_options("Cotton", ["Soybean", "Wheat"])

    assert selected_crop == ALL_AVAILABLE_CROPS


def test_district_change_resets_even_if_previous_crop_exists_in_new_options():
    # The district callback clears the widget key before the new options render.
    selected_crop = _mandi_crop_selection_for_options(None, ["Soybean", "Wheat"])

    assert selected_crop == ALL_AVAILABLE_CROPS


def test_crop_selection_returns_none_when_new_district_has_no_crops():
    assert _mandi_crop_selection_for_options("Cotton", []) is None


def test_crop_selection_preserves_an_available_crop_when_options_refresh():
    assert _mandi_crop_selection_for_options("Wheat", ["Soybean", "Wheat"]) == "Wheat"
