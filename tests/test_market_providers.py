from urllib.parse import parse_qs, urlparse

import pytest

from krishimitra.modules.market_providers import (
    CedaMarketProvider,
    DataGovInMarketProvider,
    MarketProviderError,
    RetryingJsonRequester,
)


def test_data_gov_provider_uses_documented_filters_pagination_and_unit():
    calls = []

    def requester(url):
        calls.append(url)
        query = parse_qs(urlparse(url).query)
        assert query["format"] == ["json"]
        assert query["filters[state.keyword]"] == ["Madhya Pradesh"]
        assert query["filters[district]"] == ["Indore"]
        assert query["filters[commodity]"] == ["Soybean"]
        assert int(query["limit"][0]) <= 1000
        return {
            "total": 1,
            "records": [
                {
                    "arrival_date": "14/11/2026",
                    "commodity": "Soybean",
                    "district": "Indore",
                    "market": "Market returned by provider",
                    "modal_price": 5100,
                    "unit": "INR/tonne",
                }
            ],
        }

    provider = DataGovInMarketProvider(
        "test-key",
        requester=requester,
        page_size=50,
        max_pages=2,
    )
    rows = provider.fetch(
        {
            "state": "Madhya Pradesh",
            "districts": ["Indore"],
            "commodities": [
                {"name": "Soybean", "provider_terms": ["Soybean"]}
            ],
        }
    )
    assert len(calls) == 1
    assert rows[0]["unit"] == "INR/tonne"
    assert rows[0]["market"] == "Market returned by provider"


def test_data_gov_provider_tries_crop_alias_when_primary_term_has_no_rows():
    requested_terms = []

    def requester(url):
        term = parse_qs(urlparse(url).query)["filters[commodity]"][0]
        requested_terms.append(term)
        if term == "Soybean":
            return {"total": 0, "records": []}
        return {
            "total": 1,
            "records": [
                {
                    "arrival_date": "14/11/2026",
                    "commodity": "Soyabean",
                    "district": "Indore",
                    "market": "Market returned by provider",
                    "modal_price": 5100,
                }
            ],
        }

    provider = DataGovInMarketProvider("test-key", requester=requester)
    rows = provider.fetch(
        {
            "state": "Madhya Pradesh",
            "districts": ["Indore"],
            "commodities": [
                {"name": "Soybean", "provider_terms": ["Soybean", "Soyabean"]}
            ],
        }
    )
    assert requested_terms == ["Soybean", "Soyabean"]
    assert len(rows) == 1


def test_ceda_provider_looks_up_ids_and_market_names_without_assumed_market_names():
    calls = []

    def requester(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("/agmarknet/commodities"):
            return {"commodities": [{"id": 42, "name": "Wheat"}]}
        if url.endswith("/agmarknet/geographies"):
            return {
                "geographies": [
                    {
                        "state_id": 5,
                        "state_name": "Madhya Pradesh",
                        "districts": [{"district_id": 81, "district_name": "Indore"}],
                    }
                ]
            }
        if url.endswith("/agmarknet/markets"):
            return {
                "data": [
                    {
                        "market_id": 991,
                        "market_name": "Name supplied by CEDA",
                    }
                ]
            }
        if url.endswith("/agmarknet/prices"):
            return {
                "data": [
                    {
                        "date": "2026-11-14",
                        "market_id": 991,
                        "min_price": 2500,
                        "max_price": 2700,
                        "modal_price": 2600,
                    }
                ]
            }
        raise AssertionError(f"Unexpected endpoint: {url}")

    provider = CedaMarketProvider(
        "test-key",
        requester=requester,
        price_unit="INR/quintal",
    )
    rows = provider.fetch(
        {
            "state": "Madhya Pradesh",
            "districts": ["Indore"],
            "commodities": [{"name": "Wheat"}],
        }
    )
    assert len(rows) == 1
    assert rows[0]["market"] == "Name supplied by CEDA"
    assert rows[0]["price_unit"] == "INR/quintal"
    assert calls[0][1]["headers"]["Authorization"] == "Bearer test-key"
    prices_call = next(call for call in calls if call[0].endswith("/prices"))
    assert prices_call[1]["method"] == "POST"
    assert prices_call[1]["payload"]["market_id"] == [991]


def test_retrying_requester_retries_transient_errors_with_a_bound():
    calls = []

    def request(*args, **kwargs):
        calls.append(1)
        if len(calls) < 3:
            raise MarketProviderError("temporary", status_code=503)
        return {"ok": True}

    requester = RetryingJsonRequester(
        max_retries=2,
        request=request,
        sleep=lambda _: None,
    )
    assert requester("url") == {"ok": True}
    assert len(calls) == 3


def test_retrying_requester_does_not_retry_auth_errors():
    calls = []

    def request(*args, **kwargs):
        calls.append(1)
        raise MarketProviderError("unauthorized", status_code=401)

    requester = RetryingJsonRequester(
        max_retries=4,
        request=request,
        sleep=lambda _: None,
    )
    with pytest.raises(MarketProviderError):
        requester("url")
    assert len(calls) == 1


def test_ceda_requires_an_explicit_unit_not_present_in_its_response_schema():
    provider = CedaMarketProvider("test-key", requester=lambda *args, **kwargs: {})
    with pytest.raises(MarketProviderError, match="CEDA_PRICE_UNIT"):
        provider.fetch(
            {
                "state": "Madhya Pradesh",
                "districts": ["Indore"],
                "commodities": [{"name": "Wheat"}],
            }
        )
