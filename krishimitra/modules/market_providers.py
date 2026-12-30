from __future__ import annotations

from datetime import date, timedelta
import json
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from krishimitra.modules.market_normalizer import canonical_crop


DATA_GOV_RESOURCE_URL = (
    "https://api.data.gov.in/resource/"
    "9ef84268-d588-465a-a308-a864a43d0070"
)
CEDA_API_BASE_URL = "https://api.ceda.ashoka.edu.in/v1"


class MarketProviderError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def request_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20,
) -> dict[str, Any]:
    request_headers = {"Accept": "application/json", **(headers or {})}
    body = None
    if payload is not None:
        request_headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    request = Request(url, data=body, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise MarketProviderError(
            f"Market provider returned HTTP {error.code}.",
            status_code=error.code,
        ) from error
    except (URLError, TimeoutError, json.JSONDecodeError) as error:
        raise MarketProviderError(
            f"Market provider request failed: {type(error).__name__}."
        ) from error
    if not isinstance(result, dict):
        raise MarketProviderError("Market provider returned an unexpected response.")
    return result


class RetryingJsonRequester:
    def __init__(
        self,
        *,
        max_retries: int = 2,
        request: Callable[..., dict[str, Any]] = request_json,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if max_retries < 0 or max_retries > 5:
            raise ValueError("Market provider retries must be between 0 and 5.")
        self.max_retries = max_retries
        self.request = request
        self.sleep = sleep

    def __call__(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        retryable_statuses = {429, 500, 502, 503, 504}
        for attempt in range(self.max_retries + 1):
            try:
                return self.request(*args, **kwargs)
            except MarketProviderError as error:
                if (
                    (
                        error.status_code is not None
                        and error.status_code not in retryable_statuses
                    )
                    or attempt >= self.max_retries
                ):
                    raise
                self.sleep(min(2**attempt, 8))
        raise AssertionError("Retry loop exited without a response or error.")


class DataGovInMarketProvider:
    name = "Data.gov.in / AGMARKNET"
    price_unit = "INR/quintal"

    def __init__(
        self,
        api_key: str,
        *,
        requester: Callable[..., dict[str, Any]] | None = None,
        page_size: int = 1000,
        max_pages: int = 5,
    ):
        if not 1 <= page_size <= 1000:
            raise ValueError("Data.gov.in page size must be between 1 and 1000.")
        if not 1 <= max_pages <= 10:
            raise ValueError("Data.gov.in page limit must be between 1 and 10.")
        self.api_key = api_key.strip()
        self.requester = requester or RetryingJsonRequester()
        self.page_size = page_size
        self.max_pages = max_pages

    def fetch(self, config: dict[str, Any]) -> list[dict[str, Any]]:
        if not self.api_key:
            raise MarketProviderError("DATA_GOV_IN_API_KEY is not configured.")
        records = []
        for commodity in config["commodities"]:
            for district in config["districts"]:
                for term in commodity.get("provider_terms", [commodity["name"]]):
                    offset = 0
                    term_has_records = False
                    for _ in range(self.max_pages):
                        params = {
                            "api-key": self.api_key,
                            "format": "json",
                            "offset": offset,
                            "limit": self.page_size,
                            "filters[state.keyword]": config["state"],
                            "filters[district]": district,
                            "filters[commodity]": term,
                        }
                        response = self.requester(
                            f"{DATA_GOV_RESOURCE_URL}?{urlencode(params)}"
                        )
                        page = response.get("records")
                        if not isinstance(page, list):
                            raise MarketProviderError(
                                "Data.gov.in returned an invalid records collection."
                            )
                        if any(not isinstance(row, dict) for row in page):
                            raise MarketProviderError(
                                "Data.gov.in returned a non-object market record."
                            )
                        for row in page:
                            market_row = dict(row)
                            if not market_row.get("price_unit") and not market_row.get("unit"):
                                market_row["price_unit"] = self.price_unit
                            records.append(market_row)
                        count = len(page)
                        if count == 0:
                            break
                        term_has_records = True
                        offset += count
                        total = response.get("total")
                        if total is not None and offset >= int(total):
                            break
                        if total is None and count < self.page_size:
                            break
                    if term_has_records:
                        break
        return records


class CedaMarketProvider:
    name = "CEDA Agmarknet API"

    def __init__(
        self,
        api_key: str,
        *,
        requester: Callable[..., dict[str, Any]] | None = None,
        lookback_days: int = 30,
        price_unit: str | None = None,
    ):
        self.api_key = api_key.strip()
        self.requester = requester or RetryingJsonRequester()
        self.price_unit = price_unit.strip() if price_unit else None
        if not 1 <= lookback_days <= 90:
            raise ValueError("CEDA price lookback must be between 1 and 90 days.")
        self.lookback_days = lookback_days

    def _request(
        self, path: str, *, method: str = "GET", payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return self.requester(
            f"{CEDA_API_BASE_URL}{path}",
            method=method,
            payload=payload,
            headers={"Authorization": f"Bearer {self.api_key}"},
        )

    def fetch(self, config: dict[str, Any]) -> list[dict[str, Any]]:
        if not self.api_key:
            raise MarketProviderError("CEDA_API_KEY is not configured.")
        if not self.price_unit:
            raise MarketProviderError(
                "CEDA_PRICE_UNIT must be configured because the CEDA price response schema "
                "does not declare a price unit."
            )
        commodity_rows = self._request("/agmarknet/commodities").get("commodities")
        geography_rows = self._request("/agmarknet/geographies").get("geographies")
        if not isinstance(commodity_rows, list) or not isinstance(geography_rows, list):
            raise MarketProviderError("CEDA returned invalid commodity/geography data.")
        state = next(
            (
                row
                for row in geography_rows
                if str(row.get("state_name", "")).casefold()
                == str(config["state"]).casefold()
            ),
            None,
        )
        if state is None:
            raise MarketProviderError("CEDA did not return the configured state.")

        commodities = {}
        for row in commodity_rows:
            canonical = canonical_crop(row.get("name"))
            if canonical:
                commodities.setdefault(canonical, row["id"])

        today = date.today()
        from_date = (today - timedelta(days=self.lookback_days)).isoformat()
        to_date = today.isoformat()
        records = []
        district_rows = state.get("districts", [])
        for district_name in config["districts"]:
            district = next(
                (
                    row
                    for row in district_rows
                    if str(row.get("district_name", "")).casefold()
                    == district_name.casefold()
                ),
                None,
            )
            if district is None:
                continue
            for commodity in config["commodities"]:
                commodity_id = commodities.get(commodity["name"])
                if commodity_id is None:
                    continue
                market_response = self._request(
                    "/agmarknet/markets",
                    method="POST",
                    payload={
                        "commodity_id": commodity_id,
                        "state_id": state["state_id"],
                        "district_id": district["district_id"],
                        "indicator": "price",
                    },
                )
                markets = market_response.get("data")
                if not isinstance(markets, list):
                    raise MarketProviderError("CEDA returned an invalid market list.")
                if any(not isinstance(row, dict) for row in markets):
                    raise MarketProviderError("CEDA returned a non-object market record.")
                market_names = {
                    row.get("market_id"): row.get("market_name")
                    for row in markets
                    if row.get("market_id") is not None and row.get("market_name")
                }
                if not market_names:
                    continue
                price_response = self._request(
                    "/agmarknet/prices",
                    method="POST",
                    payload={
                        "commodity_id": commodity_id,
                        "state_id": state["state_id"],
                        "district_id": [district["district_id"]],
                        "market_id": list(market_names),
                        "from_date": from_date,
                        "to_date": to_date,
                    },
                )
                price_rows = price_response.get("data")
                if not isinstance(price_rows, list):
                    raise MarketProviderError("CEDA returned invalid market price data.")
                for row in price_rows:
                    if not isinstance(row, dict):
                        raise MarketProviderError("CEDA returned a non-object price record.")
                    market_name = market_names.get(row.get("market_id"))
                    if market_name:
                        records.append(
                            {
                                "date": row.get("date"),
                                "commodity": commodity["name"],
                                "district": district_name,
                                "market": market_name,
                                "min_price": row.get("min_price"),
                                "max_price": row.get("max_price"),
                                "modal_price": row.get("modal_price"),
                                "price_unit": self.price_unit,
                            }
                        )
        return records
