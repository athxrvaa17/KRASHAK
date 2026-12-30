import pytest

from app import _market_status_message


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
