from __future__ import annotations

from datetime import date
import json

import pytest
import requests

from krishimitra.modules.dharun_mandi_client import (
    DHARUN_COMMODITIES_PATH,
    DHARUN_MANDI_PATH,
    DharunAPIError,
    DharunMandiClient,
)


class FakeResponse:
    def __init__(self, status_code=200, payload=None, json_error=None):
        self.status_code = status_code
        self.payload = payload if payload is not None else {"data": [], "meta": {}}
        self.json_error = json_error

    def json(self):
        if self.json_error:
            raise self.json_error
        return self.payload


def test_price_request_uses_query_params_and_optional_bearer_key():
    calls = []

    def request_get(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse(payload={"data": [], "meta": {"source": {"name": "Dharun"}}})

    client = DharunMandiClient(
        "optional-test-key",
        request_get=request_get,
        max_retries=0,
    )
    result = client.fetch_mandi_prices(
        state="Madhya Pradesh",
        district="Indore",
        market="API market",
        commodity="Soybean",
        date=date.today().isoformat(),
        limit=100,
    )

    url, options = calls[0]
    assert url.endswith(DHARUN_MANDI_PATH)
    assert options["params"] == {
        "state": "Madhya Pradesh",
        "district": "Indore",
        "market": "API market",
        "commodity": "Soybean",
        "date": date.today().isoformat(),
        "limit": 100,
    }
    assert options["headers"]["Authorization"] == "Bearer optional-test-key"
    assert options["timeout"] == 20
    assert result["meta"]["source"]["name"] == "Dharun"


def test_request_without_api_key_does_not_send_authentication_header():
    calls = []
    client = DharunMandiClient(
        "",
        request_get=lambda url, **kwargs: (
            calls.append(kwargs) or FakeResponse(payload={"data": [], "meta": {}})
        ),
        max_retries=0,
    )
    assert client.fetch_mandi_commodities(state="Madhya Pradesh")["data"] == []
    assert calls[0]["headers"] == {"Accept": "application/json"}
    assert calls[0]["params"] == {"state": "Madhya Pradesh"}


def test_invalid_json_and_invalid_response_structure_are_rejected():
    client = DharunMandiClient(
        request_get=lambda *args, **kwargs: FakeResponse(
            json_error=json.JSONDecodeError("invalid", "{", 0)
        ),
        max_retries=0,
    )
    with pytest.raises(DharunAPIError, match="invalid JSON"):
        client.fetch_mandi_prices()

    malformed = DharunMandiClient(
        request_get=lambda *args, **kwargs: FakeResponse(payload={"records": []}),
        max_retries=0,
    )
    with pytest.raises(DharunAPIError, match="data and object-valued meta"):
        malformed.fetch_mandi_prices()


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (401, "HTTP 401"),
        (403, "HTTP 403"),
        (404, "HTTP 404"),
        (429, "HTTP 429"),
        (500, "HTTP 500"),
    ],
)
def test_documented_http_failures_are_reported_without_request_secrets(status, message):
    client = DharunMandiClient(
        "do-not-print",
        request_get=lambda *args, **kwargs: FakeResponse(status_code=status),
        max_retries=0,
    )
    with pytest.raises(DharunAPIError) as error:
        client.fetch_mandi_prices()
    assert message in str(error.value)
    assert "do-not-print" not in str(error.value)


def test_timeouts_retry_a_bounded_number_of_times_and_are_sanitized():
    calls = []

    def timeout(*args, **kwargs):
        calls.append(1)
        raise requests.Timeout("private query details should not appear")

    client = DharunMandiClient(
        "do-not-print",
        request_get=timeout,
        max_retries=2,
        sleep=lambda _: None,
    )
    with pytest.raises(DharunAPIError, match="timed out after 20s") as error:
        client.fetch_mandi_prices()
    assert len(calls) == 3
    assert "do-not-print" not in str(error.value)
    assert "private query details" not in str(error.value)


@pytest.mark.parametrize("status", [429, 500])
def test_transient_http_errors_retry_only_up_to_the_configured_limit(status):
    calls = []

    def unavailable(*args, **kwargs):
        calls.append(1)
        return FakeResponse(status_code=status)

    client = DharunMandiClient(
        request_get=unavailable,
        max_retries=1,
        sleep=lambda _: None,
    )
    with pytest.raises(DharunAPIError):
        client.fetch_mandi_prices()
    assert len(calls) == 2


def test_historical_request_uses_date_filter_and_enforces_rolling_window():
    calls = []

    def request_get(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith(DHARUN_COMMODITIES_PATH):
            return FakeResponse(payload={"data": [{"commodity": "Gehu"}], "meta": {}})
        return FakeResponse(payload={"data": [], "meta": {}})

    client = DharunMandiClient(
        request_get=request_get,
        max_retries=0,
    )
    today = date.today().isoformat()
    result = client.fetch_historical_prices(
        state="Madhya Pradesh",
        start_date=today,
        end_date=today,
        commodity="Wheat",
    )
    assert result["data"] == []
    assert calls[1][0].endswith(DHARUN_MANDI_PATH)
    assert calls[1][1]["params"]["date"] == today
    assert calls[1][1]["params"]["commodity"] == "Gehu"

    with pytest.raises(ValueError, match="rolling 30-day"):
        client.fetch_mandi_prices(date="2000-01-01")


def test_commodity_validation_uses_the_documented_endpoint():
    urls = []
    client = DharunMandiClient(
        request_get=lambda url, **kwargs: (
            urls.append(url) or FakeResponse(payload={"data": [], "meta": {}})
        ),
        max_retries=0,
    )
    assert client.test_api_connection()["ok"] is True
    assert urls[0].endswith(DHARUN_COMMODITIES_PATH)


def test_latest_prices_uses_api_accepted_commodity_alias():
    calls = []

    def request_get(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith(DHARUN_COMMODITIES_PATH):
            return FakeResponse(payload={"data": [{"commodity": "Soyabean"}], "meta": {}})
        return FakeResponse(
            payload={"data": [{"commodity": "Soyabean", "modal_price": 5700}], "meta": {}}
        )

    client = DharunMandiClient(request_get=request_get, max_retries=0)
    result = client.fetch_latest_prices(
        state="Madhya Pradesh",
        commodity_names=["Soybean"],
    )
    assert result["data"][0]["commodity"] == "Soyabean"
    assert calls[1][1]["params"]["commodity"] == "Soyabean"
