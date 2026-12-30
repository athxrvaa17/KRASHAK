from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import logging
import os
import time
from typing import Any, Callable, Mapping

import requests


DHARUN_API_BASE_URL = "https://api.dharun.dev"
DHARUN_MANDI_PATH = "/v1/mandi"
DHARUN_COMMODITIES_PATH = "/v1/mandi/commodities"
DHARUN_API_DOCUMENTATION_URL = "https://api.dharun.dev/docs/mandi"
LOGGER = logging.getLogger(__name__)


class DharunAPIError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        endpoint: str | None = None,
        is_unreachable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.endpoint = endpoint
        self.is_unreachable = is_unreachable
        endpoint_text = f" at {endpoint}" if endpoint else ""
        LOGGER.warning("Dharun API error%s: %s", endpoint_text, message)


def _validate_payload(payload: Any, endpoint: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise DharunAPIError(
            f"Dharun {endpoint} returned a non-object JSON response.",
            endpoint=endpoint,
        )
    if not isinstance(payload.get("data"), list) or not isinstance(
        payload.get("meta"), dict
    ):
        raise DharunAPIError(
            f"Dharun {endpoint} response must contain list-valued data and object-valued meta.",
            endpoint=endpoint,
        )
    if any(not isinstance(row, dict) for row in payload["data"]):
        raise DharunAPIError(
            f"Dharun {endpoint} response contains a non-object data record.",
            endpoint=endpoint,
        )
    return payload


class DharunMandiClient:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        timeout_seconds: float = 20,
        max_retries: int = 2,
        base_url: str = DHARUN_API_BASE_URL,
        request_get: Callable[..., Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("Dharun request timeout must be greater than zero.")
        if max_retries < 0 or max_retries > 5:
            raise ValueError("Dharun retries must be between 0 and 5.")
        self.api_key = (api_key if api_key is not None else os.getenv("DHARUN_API_KEY", "")).strip()
        self.timeout_seconds = float(timeout_seconds)
        self.max_retries = max_retries
        self.base_url = base_url.rstrip("/")
        self.request_get = request_get or requests.get
        self.sleep = sleep

    @property
    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _get(self, path: str, params: Mapping[str, Any]) -> dict[str, Any]:
        for attempt in range(self.max_retries + 1):
            try:
                response = self.request_get(
                    f"{self.base_url}{path}",
                    params=dict(params),
                    headers=self._headers,
                    timeout=self.timeout_seconds,
                )
            except (requests.Timeout, TimeoutError) as error:
                if attempt < self.max_retries:
                    self.sleep(min(0.25 * (2**attempt), 2))
                    continue
                raise DharunAPIError(
                    f"Dharun GET {path} timed out after {self.timeout_seconds:g}s.",
                    endpoint=path,
                    is_unreachable=True,
                ) from error
            except requests.ConnectionError as error:
                if attempt < self.max_retries:
                    self.sleep(min(0.25 * (2**attempt), 2))
                    continue
                raise DharunAPIError(
                    f"Could not connect to Dharun GET {path}.",
                    endpoint=path,
                    is_unreachable=True,
                ) from error
            except requests.RequestException as error:
                raise DharunAPIError(
                    f"Dharun GET {path} failed ({type(error).__name__}).",
                    endpoint=path,
                ) from error

            status = int(response.status_code)
            if status in {429, 500, 502, 503, 504} and attempt < self.max_retries:
                self.sleep(min(0.25 * (2**attempt), 2))
                continue
            if status == 401:
                raise DharunAPIError(
                    "Dharun rejected the request (HTTP 401); check the optional DHARUN_API_KEY.",
                    status_code=status,
                    endpoint=path,
                )
            if status == 403:
                raise DharunAPIError(
                    "Dharun denied the request (HTTP 403); check API access or the optional key.",
                    status_code=status,
                    endpoint=path,
                )
            if status == 404:
                raise DharunAPIError(
                    f"Dharun endpoint {path} was not found (HTTP 404).",
                    status_code=status,
                    endpoint=path,
                )
            if status == 429:
                raise DharunAPIError(
                    "Dharun rate limit reached (HTTP 429); retry after the provider's limit resets.",
                    status_code=status,
                    endpoint=path,
                )
            if status >= 500:
                raise DharunAPIError(
                    f"Dharun server error (HTTP {status}) at {path}.",
                    status_code=status,
                    endpoint=path,
                )
            if status < 200 or status >= 300:
                raise DharunAPIError(
                    f"Dharun request failed with HTTP {status} at {path}.",
                    status_code=status,
                    endpoint=path,
                )
            try:
                payload = response.json()
            except (ValueError, requests.JSONDecodeError) as error:
                raise DharunAPIError(
                    f"Dharun GET {path} returned invalid JSON.",
                    status_code=status,
                    endpoint=path,
                ) from error
            return _validate_payload(payload, path)

        raise DharunAPIError(f"Dharun GET {path} failed after retries.", endpoint=path)

    def fetch_mandi_prices(
        self,
        *,
        state: str | None = None,
        district: str | None = None,
        market: str | None = None,
        commodity: str | None = None,
        date: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        if not 1 <= int(limit) <= 1000:
            raise ValueError("Dharun mandi limit must be between 1 and 1000.")
        params: dict[str, Any] = {"limit": int(limit)}
        for key, value in (
            ("state", state),
            ("district", district),
            ("market", market),
            ("commodity", commodity),
        ):
            if value is not None and str(value).strip():
                params[key] = str(value).strip()
        if date is not None:
            try:
                parsed_date = datetime.strptime(date, "%Y-%m-%d").date()
            except (TypeError, ValueError) as error:
                raise ValueError("Dharun date must use YYYY-MM-DD.") from error
            today = datetime.now(timezone.utc).date()
            if parsed_date < today - timedelta(days=29) or parsed_date > today:
                raise ValueError("Dharun historical dates must be within its rolling 30-day window.")
            params["date"] = parsed_date.isoformat()
        return self._get(DHARUN_MANDI_PATH, params)

    def fetch_mandi_commodities(
        self, *, state: str | None = None
    ) -> dict[str, Any]:
        params = {"state": state.strip()} if state and state.strip() else {}
        return self._get(DHARUN_COMMODITIES_PATH, params)

    def fetch_latest_prices(
        self,
        *,
        state: str,
        commodity_names: list[str] | None = None,
        limit: int = 1000,
    ) -> dict[str, Any]:
        available = self.fetch_mandi_commodities(state=state)
        available_names = [
            str(row["commodity"]).strip()
            for row in available["data"]
            if isinstance(row.get("commodity"), str) and row["commodity"].strip()
        ]
        if commodity_names is None:
            selected = available_names
        else:
            from krishimitra.modules.market_normalizer import canonical_crop

            wanted = {
                canonical_crop(name) or name.casefold() for name in commodity_names
            }
            selected = [
                name
                for name in available_names
                if (canonical_crop(name) or name.casefold()) in wanted
            ]
        rows: list[dict[str, Any]] = []
        source_metadata: list[dict[str, Any]] = [available["meta"]]
        for commodity in selected:
            response = self.fetch_mandi_prices(
                state=state,
                commodity=commodity,
                limit=limit,
            )
            rows.extend(response["data"])
            source_metadata.append(response["meta"])
        return {
            "data": rows,
            "meta": {
                "source": available["meta"].get("source"),
                "commodity_list": available["data"],
                "responses": source_metadata,
            },
        }

    def fetch_historical_prices(
        self,
        *,
        state: str,
        start_date: date | str,
        end_date: date | str,
        commodity: str | None = None,
        district: str | None = None,
        market: str | None = None,
        limit: int = 1000,
    ) -> dict[str, Any]:
        start = date.fromisoformat(start_date) if isinstance(start_date, str) else start_date
        end = date.fromisoformat(end_date) if isinstance(end_date, str) else end_date
        today = datetime.now(timezone.utc).date()
        if start > end:
            raise ValueError("Historical start date cannot be after end date.")
        if (end - start).days >= 30 or start < today - timedelta(days=29) or end > today:
            raise ValueError("Dharun historical dates must fit within its rolling 30-day window.")
        if commodity:
            from krishimitra.modules.market_normalizer import canonical_crop

            available = self.fetch_mandi_commodities(state=state)["data"]
            canonical = canonical_crop(commodity)
            exact_name = next(
                (
                    row["commodity"]
                    for row in available
                    if isinstance(row.get("commodity"), str)
                    and canonical_crop(row["commodity"]) == canonical
                    and canonical is not None
                ),
                None,
            )
            if exact_name is None:
                raise DharunAPIError(
                    f"Commodity {commodity!r} is not listed by Dharun for {state}.",
                    endpoint=DHARUN_COMMODITIES_PATH,
                )
            commodity = exact_name
        rows: list[dict[str, Any]] = []
        metadata: list[dict[str, Any]] = []
        current = start
        while current <= end:
            response = self.fetch_mandi_prices(
                state=state,
                district=district,
                market=market,
                commodity=commodity,
                date=current.isoformat(),
                limit=limit,
            )
            rows.extend(response["data"])
            metadata.append(response["meta"])
            current += timedelta(days=1)
        return {
            "data": rows,
            "meta": {
                "source": metadata[0].get("source") if metadata else None,
                "responses": metadata,
            },
        }

    def test_api_connection(self, *, state: str = "Madhya Pradesh") -> dict[str, Any]:
        response = self.fetch_mandi_commodities(state=state)
        source = response["meta"].get("source")
        return {
            "ok": True,
            "endpoint": DHARUN_COMMODITIES_PATH,
            "source": source,
            "available_commodity_count": len(response["data"]),
        }
