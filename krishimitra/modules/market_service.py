from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Mapping

from krishimitra.modules.market_normalizer import normalize_market_records
from krishimitra.modules.market_providers import (
    CedaMarketProvider,
    DataGovInMarketProvider,
    MarketProviderError,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "data" / "market" / "config.json"
DEFAULT_CACHE_PATH = PROJECT_ROOT / "data" / "market" / "latest.json"


class MarketCacheError(RuntimeError):
    pass


@dataclass(frozen=True)
class MarketSettings:
    provider: str
    data_gov_in_api_key: str
    ceda_api_key: str
    ceda_price_unit: str
    cache_ttl_seconds: int
    stale_threshold_hours: float
    max_retries: int

    @classmethod
    def from_sources(
        cls,
        *,
        environment: Mapping[str, str] | None = None,
        secrets: Mapping[str, Any] | None = None,
    ) -> "MarketSettings":
        values = dict(environment if environment is not None else os.environ)
        for key, value in (secrets or {}).items():
            if value is not None and str(value).strip():
                values[key] = str(value)
        ttl = int(values.get("MARKET_CACHE_TTL_SECONDS", "900"))
        stale_hours = float(values.get("MARKET_STALE_THRESHOLD_HOURS", "24"))
        retries = int(values.get("MARKET_MAX_RETRIES", "2"))
        if ttl < 0 or stale_hours < 0:
            raise ValueError("Market cache TTL and stale threshold cannot be negative.")
        if retries < 0 or retries > 5:
            raise ValueError("Market provider retries must be between 0 and 5.")
        provider = values.get("MARKET_DATA_PROVIDER", "auto").strip().casefold()
        if provider not in {"auto", "data.gov.in", "ceda", "offline"}:
            raise ValueError("MARKET_DATA_PROVIDER must be auto, data.gov.in, ceda, or offline.")
        return cls(
            provider=provider,
            data_gov_in_api_key=values.get("DATA_GOV_IN_API_KEY", "").strip(),
            ceda_api_key=values.get("CEDA_API_KEY", "").strip(),
            ceda_price_unit=values.get("CEDA_PRICE_UNIT", "").strip(),
            cache_ttl_seconds=ttl,
            stale_threshold_hours=stale_hours,
            max_retries=retries,
        )

    def selected_provider(self) -> str | None:
        if self.provider == "offline":
            return None
        if self.provider == "auto":
            if self.data_gov_in_api_key:
                return "data.gov.in"
            if self.ceda_api_key:
                return "ceda"
            return None
        return self.provider

    def create_provider(self):
        selected = self.selected_provider()
        if selected == "data.gov.in" and self.data_gov_in_api_key:
            return DataGovInMarketProvider(
                self.data_gov_in_api_key,
                requester=_requester(self.max_retries),
            )
        if selected == "ceda" and self.ceda_api_key:
            return CedaMarketProvider(
                self.ceda_api_key,
                requester=_requester(self.max_retries),
                price_unit=self.ceda_price_unit or None,
            )
        return None

    def unavailable_message(self) -> str:
        selected = self.selected_provider()
        if self.provider == "offline":
            return "MARKET_DATA_PROVIDER is set to offline; live market fetching is disabled."
        if selected == "data.gov.in":
            return "Set DATA_GOV_IN_API_KEY to enable Data.gov.in / AGMARKNET prices."
        if selected == "ceda":
            return (
                "Set CEDA_API_KEY and verify/set CEDA_PRICE_UNIT (for example, "
                "INR/quintal) because the CEDA response schema does not declare units."
            )
        return (
            "No market API key is configured. Set DATA_GOV_IN_API_KEY or CEDA_API_KEY, "
            "or select a provider in environment variables / Streamlit secrets."
        )


def _requester(max_retries: int):
    from krishimitra.modules.market_providers import RetryingJsonRequester

    return RetryingJsonRequester(max_retries=max_retries)


def load_market_config(path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    with path.open(encoding="utf-8") as file:
        config = json.load(file)
    if not isinstance(config, dict):
        raise ValueError("Market configuration must be a JSON object.")
    if not isinstance(config.get("state"), str) or not config["state"].strip():
        raise ValueError("Market configuration must include a state.")
    if (
        not isinstance(config.get("districts"), list)
        or not config["districts"]
        or any(not isinstance(item, str) or not item.strip() for item in config["districts"])
    ):
        raise ValueError("Market configuration must include valid districts.")
    if (
        not isinstance(config.get("commodities"), list)
        or not config["commodities"]
        or any(
            not isinstance(item, dict)
            or not isinstance(item.get("name"), str)
            or not item["name"].strip()
            for item in config["commodities"]
        )
    ):
        raise ValueError("Market configuration must include districts and commodities.")
    return config


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _read_cache(path: Path) -> dict[str, Any] | None:
    try:
        with path.open(encoding="utf-8") as file:
            snapshot = json.load(file)
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as error:
        raise MarketCacheError(f"Could not read cached market data: {error}") from error
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("records"), list):
        raise MarketCacheError("Cached market data has an unexpected structure.")
    if any(not isinstance(row, dict) for row in snapshot["records"]):
        raise MarketCacheError("Cached market data includes an invalid record.")
    if not isinstance(snapshot.get("fetched_at"), str) or not snapshot["fetched_at"]:
        raise MarketCacheError("Cached market data is missing its fetch timestamp.")
    try:
        _parse_timestamp(snapshot["fetched_at"])
    except ValueError as error:
        raise MarketCacheError("Cached market data has an invalid fetch timestamp.") from error
    return snapshot


def _write_cache(path: Path, snapshot: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=path.name + ".",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_file.write(json.dumps(snapshot, ensure_ascii=False, indent=2))
            temporary_path = Path(temporary_file.name)
        temporary_path.replace(path)
    except OSError as error:
        raise MarketCacheError(f"Could not persist successful market data: {error}") from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def _with_freshness(
    snapshot: dict[str, Any],
    *,
    now: datetime,
    stale_threshold_hours: float,
    cache_ttl_seconds: int,
    error: str | None = None,
) -> dict[str, Any]:
    age = max(0.0, (now - _parse_timestamp(snapshot["fetched_at"])).total_seconds())
    latest_observation = max(
        (str(row.get("date", "")) for row in snapshot["records"]),
        default=None,
    )
    observation_age = 0.0
    if latest_observation:
        try:
            observation_date = datetime.fromisoformat(latest_observation).date()
            observation_age = max(
                0.0,
                (now.date() - observation_date).days * 86400.0,
            )
        except ValueError:
            observation_age = float("inf")
    stale = max(age, observation_age) > stale_threshold_hours * 3600
    return {
        **snapshot,
        "age_seconds": age,
        "latest_observation_date": latest_observation,
        "observation_age_seconds": observation_age,
        "stale": stale,
        "freshness": "stale" if stale else "fresh",
        "cache_ttl_seconds": cache_ttl_seconds,
        "stale_threshold_hours": stale_threshold_hours,
        "error": error,
        "status": "stale" if error or stale else "success",
    }


def get_market_snapshot(
    settings: MarketSettings,
    *,
    config_path: Path = DEFAULT_CONFIG_PATH,
    cache_path: Path = DEFAULT_CACHE_PATH,
    force_refresh: bool = False,
    now: datetime | None = None,
    provider: Any | None = None,
) -> dict[str, Any]:
    current_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    config = load_market_config(config_path)
    cached = _read_cache(cache_path)
    if cached is not None:
        cached_result = _with_freshness(
            cached,
            now=current_time,
            stale_threshold_hours=settings.stale_threshold_hours,
            cache_ttl_seconds=settings.cache_ttl_seconds,
        )
        if (
            not force_refresh
            and cached_result["age_seconds"] <= settings.cache_ttl_seconds
        ):
            return cached_result

    active_provider = provider if provider is not None else settings.create_provider()
    if active_provider is None:
        message = settings.unavailable_message()
        if cached is not None:
            return _with_freshness(
                cached,
                now=current_time,
                stale_threshold_hours=settings.stale_threshold_hours,
                cache_ttl_seconds=settings.cache_ttl_seconds,
                error=message,
            )
        return {
            "records": [],
            "source": None,
            "fetched_at": None,
            "status": "unavailable",
            "freshness": "unavailable",
            "stale": False,
            "error": message,
            "cache_ttl_seconds": settings.cache_ttl_seconds,
            "stale_threshold_hours": settings.stale_threshold_hours,
        }

    fetched_at = current_time.isoformat()
    try:
        raw_records = active_provider.fetch(config)
        source = active_provider.name
        records, stats = normalize_market_records(
            raw_records,
            source=source,
            fetched_at=fetched_at,
            allowed_districts=config["districts"],
            allowed_commodities=[item["name"] for item in config["commodities"]],
            default_price_unit=getattr(active_provider, "price_unit", None),
        )
        if stats["received_count"] and not stats["valid_count"]:
            raise MarketProviderError(
                "The provider returned records, but none passed market normalization."
            )
        new_snapshot = {
            "records": records,
            "source": source,
            "fetched_at": fetched_at,
            "stats": stats,
        }
        _write_cache(cache_path, new_snapshot)
        return _with_freshness(
            new_snapshot,
            now=current_time,
            stale_threshold_hours=settings.stale_threshold_hours,
            cache_ttl_seconds=settings.cache_ttl_seconds,
        )
    except (MarketProviderError, MarketCacheError, OSError, ValueError, TypeError, KeyError) as error:
        message = str(error)
        if cached is not None:
            return _with_freshness(
                cached,
                now=current_time,
                stale_threshold_hours=settings.stale_threshold_hours,
                cache_ttl_seconds=settings.cache_ttl_seconds,
                error=message,
            )
        return {
            "records": [],
            "source": getattr(active_provider, "name", None),
            "fetched_at": None,
            "status": "error",
            "freshness": "unavailable",
            "stale": False,
            "error": message,
            "cache_ttl_seconds": settings.cache_ttl_seconds,
            "stale_threshold_hours": settings.stale_threshold_hours,
        }


def latest_market_quote(records: list[dict[str, Any]], crop: str) -> dict[str, Any] | None:
    from krishimitra.modules.market_normalizer import canonical_crop

    canonical = canonical_crop(crop)
    matches = [
        row
        for row in records
        if canonical_crop(row.get("crop")) == canonical and canonical is not None
    ]
    return max(
        matches,
        key=lambda row: (
            str(row.get("date", "")),
            str(row.get("market", "")).casefold(),
        ),
        default=None,
    )
