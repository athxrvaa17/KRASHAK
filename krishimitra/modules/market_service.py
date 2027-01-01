from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import logging
from math import isfinite
import os
from pathlib import Path
import re
import tempfile
import threading
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from krishimitra.modules.dharun_mandi_client import (
    DHARUN_API_DOCUMENTATION_URL,
    DharunAPIError,
    DharunMandiClient,
)
from krishimitra.modules.market_normalizer import (
    canonical_crop,
    canonical_district,
    market_crop_name,
    normalize_market_records,
)
from krishimitra.modules.msp import get_msp_reference, load_msp_records


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "data" / "market" / "config.json"
DEFAULT_DATA_PATH = PROJECT_ROOT / "data" / "market" / "mandi_prices.csv"
DEFAULT_METADATA_PATH = PROJECT_ROOT / "data" / "market" / "sync_metadata.json"
MARKET_SOURCE = "Dharun India API"
# Agmarknet/Dharun may publish the two Nimar districts under their legacy names.
# Keep the user-facing district names canonical while querying both provider labels.
DISTRICT_QUERY_NAMES = {
    "Khargone": ("Khargone", "West Nimar"),
    "Khandwa": ("Khandwa", "East Nimar"),
}
LOGGER = logging.getLogger(__name__)
_SYNC_LOCK = threading.Lock()
CSV_FIELDS = (
    "state",
    "district",
    "market",
    "commodity",
    "crop",
    "variety",
    "grade",
    "arrival_date",
    "date",
    "min_price",
    "max_price",
    "modal_price",
    "unit",
    "min_price_inr_per_quintal",
    "max_price_inr_per_quintal",
    "modal_price_inr_per_quintal",
    "price_unit",
    "source",
    "source_metadata",
    "source_values",
    "fetched_at",
)


class MarketCacheError(RuntimeError):
    pass


@dataclass(frozen=True)
class MarketSettings:
    dharun_api_key: str
    cache_ttl_seconds: int
    stale_threshold_hours: float
    max_retries: int
    timeout_seconds: float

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
        ttl = int(values.get("MARKET_CACHE_TTL", "3600"))
        stale_hours = float(values.get("MARKET_STALE_THRESHOLD_HOURS", "48"))
        retries = int(values.get("MARKET_MAX_RETRIES", "2"))
        timeout = float(values.get("DHARUN_TIMEOUT_SECONDS", "20"))
        if ttl < 0 or stale_hours < 0:
            raise ValueError("Market cache TTL and stale threshold cannot be negative.")
        if retries < 0 or retries > 5:
            raise ValueError("Market retries must be between 0 and 5.")
        if timeout <= 0:
            raise ValueError("Dharun request timeout must be greater than zero.")
        return cls(
            dharun_api_key=values.get("DHARUN_API_KEY", "").strip(),
            cache_ttl_seconds=ttl,
            stale_threshold_hours=stale_hours,
            max_retries=retries,
            timeout_seconds=timeout,
        )

    def create_client(self) -> DharunMandiClient:
        return DharunMandiClient(
            api_key=self.dharun_api_key,
            timeout_seconds=self.timeout_seconds,
            max_retries=self.max_retries,
        )


def load_market_config(path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8") as file:
            config = json.load(file)
    except (OSError, json.JSONDecodeError) as error:
        raise MarketCacheError(f"Could not read market configuration: {error}") from error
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
    market_config = config.get("markets", {})
    if not isinstance(market_config, dict) or any(
        district not in config["districts"]
        or not isinstance(markets, list)
        or any(not isinstance(market, str) or not market.strip() for market in markets)
        for district, markets in market_config.items()
    ):
        raise ValueError("Configured market queries must belong to valid districts.")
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
        raise ValueError("Market configuration must include valid commodities.")
    return config


def _utc_now(now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def _iso_timestamp(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _read_metadata(path: Path) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8") as file:
            metadata = json.load(file)
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as error:
        raise MarketCacheError(f"Could not read market sync metadata: {error}") from error
    if not isinstance(metadata, dict):
        raise MarketCacheError("Market sync metadata must be a JSON object.")
    return metadata


def _atomic_write(path: Path, writer: Any, *, mode: str = "w") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode=mode,
            encoding="utf-8",
            newline="" if mode == "w" else None,
            dir=path.parent,
            prefix=f"{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as file:
            temporary_path = Path(file.name)
            writer(file)
        temporary_path.replace(path)
    except OSError as error:
        raise MarketCacheError(f"Could not persist {path.name}: {error}") from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def _write_metadata(path: Path, metadata: dict[str, Any]) -> None:
    _atomic_write(
        path,
        lambda file: json.dump(metadata, file, ensure_ascii=False, indent=2),
    )


def _json_value(value: str, field: str, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError as error:
        raise MarketCacheError(f"Market CSV has invalid {field} JSON.") from error


def _read_records(path: Path, config: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        with path.open(encoding="utf-8", newline="") as file:
            reader = csv.DictReader(file)
            if reader.fieldnames is None:
                raise MarketCacheError("Market CSV has no header row.")
            if not set(CSV_FIELDS).issubset(reader.fieldnames):
                raise MarketCacheError("Market CSV does not match the Dharun record schema.")
            records = list(reader)
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise MarketCacheError(f"Could not read stored market records: {error}") from error

    normalized_rows = []
    for row in records:
        if row.get("source") != MARKET_SOURCE:
            raise MarketCacheError("Stored market CSV contains a non-Dharun source record.")
        for field in ("min_price", "max_price", "modal_price"):
            if row.get(field):
                try:
                    row[field] = float(row[field])
                except ValueError as error:
                    raise MarketCacheError(f"Stored market CSV has invalid {field}.") from error
        row["source_metadata"] = _json_value(
            row.get("source_metadata", ""), "source_metadata", {}
        )
        row["source_values"] = _json_value(row.get("source_values", ""), "source_values", {})
        normalized_rows.append(row)
    checked, _ = normalize_market_records(
        normalized_rows,
        source=MARKET_SOURCE,
        fetched_at="",
        allowed_districts=config["districts"],
        allowed_commodities=[item["name"] for item in config["commodities"]],
        default_price_unit="INR/quintal",
        expected_state=config["state"],
    )
    if len(checked) != len(normalized_rows):
        raise MarketCacheError("Stored market CSV contains invalid or out-of-scope records.")
    for old, current in zip(normalized_rows, checked):
        current["fetched_at"] = old.get("fetched_at", "")
        current["source"] = old["source"]
        current["source_metadata"] = old["source_metadata"]
        current["source_values"] = old["source_values"]
    return checked


def _write_records(path: Path, records: list[dict[str, Any]]) -> None:
    def write(file: Any) -> None:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for record in records:
            output = dict(record)
            output["source_metadata"] = json.dumps(
                output.get("source_metadata", {}), ensure_ascii=False, sort_keys=True
            )
            output["source_values"] = json.dumps(
                output.get("source_values", {}), ensure_ascii=False, sort_keys=True
            )
            writer.writerow(output)

    _atomic_write(path, write)


def _record_key(record: dict[str, Any]) -> tuple[str, ...]:
    return (
        str(record.get("state", "")).casefold(),
        str(record.get("district", "")).casefold(),
        str(record.get("market", "")).casefold(),
        str(record.get("commodity") or record.get("crop", "")).casefold(),
        str(record.get("variety", "")).casefold(),
        str(record.get("grade", "")).casefold(),
        str(record.get("arrival_date") or record.get("date", "")),
    )


def _merge_records(
    existing: list[dict[str, Any]], incoming: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int]:
    merged = {_record_key(row): dict(row) for row in existing}
    changed = 0
    for row in incoming:
        key = _record_key(row)
        if key not in merged or merged[key] != row:
            changed += 1
            merged[key] = dict(row)
    return sorted(
        merged.values(),
        key=lambda row: (
            row["arrival_date"],
            row["commodity"],
            row["district"],
            row["market"].casefold(),
            row["variety"].casefold(),
            row["grade"].casefold(),
        ),
    ), changed


def _snapshot(
    records: list[dict[str, Any]],
    metadata: dict[str, Any],
    *,
    now: datetime,
    settings: MarketSettings,
    error: str | None = None,
    sync_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    latest_observation = max(
        (str(row.get("arrival_date") or row.get("date") or "") for row in records),
        default=None,
    )
    latest_fetch = metadata.get("last_successful_sync_at") or max(
        (str(row.get("fetched_at") or "") for row in records),
        default=None,
    )
    age_seconds = 0.0
    parsed_fetch = _parse_timestamp(latest_fetch)
    if parsed_fetch is not None:
        age_seconds = max(0.0, (now - parsed_fetch).total_seconds())
    observation_age_hours = 0.0
    if latest_observation:
        try:
            report_day = date.fromisoformat(latest_observation)
            local_day = now.astimezone(ZoneInfo("Asia/Kolkata")).date()
            observation_age_hours = max(0, (local_day - report_day).days) * 24.0
        except ValueError:
            observation_age_hours = float("inf")
    if not records:
        freshness = "UNAVAILABLE"
    elif observation_age_hours > settings.stale_threshold_hours:
        freshness = "STALE"
    else:
        freshness = "RECENT"
    availability_status = metadata.get("availability_status", "NOT_CHECKED")
    if records and freshness == "STALE":
        availability_status = "STORED_DATA_STALE"
    result = {
        "records": records,
        "source": MARKET_SOURCE if (records or metadata.get("last_successful_sync_at")) else None,
        "fetched_at": latest_fetch,
        "last_successful_sync_at": metadata.get("last_successful_sync_at"),
        "last_attempted_at": metadata.get("last_attempted_at"),
        "last_failed_sync_attempt": metadata.get("last_failed_sync_attempt"),
        "last_failed_error": metadata.get("last_failed_error"),
        "source_metadata": metadata.get("source_metadata", {}),
        "available_commodities": metadata.get("available_commodities", []),
        "stats": metadata.get("stats", {}),
        "status": availability_status,
        "availability_status": availability_status,
        "api_connection_result": metadata.get("api_connection_result"),
        "diagnostics": metadata.get("diagnostics", {}),
        "no_data_reason": metadata.get("no_data_reason"),
        "freshness": freshness,
        "stale": freshness == "STALE",
        "latest_observation_date": latest_observation,
        "observation_age_hours": observation_age_hours,
        "age_seconds": age_seconds,
        "cache_ttl_seconds": settings.cache_ttl_seconds,
        "stale_threshold_hours": settings.stale_threshold_hours,
        "error": error if error is not None else metadata.get("last_error"),
    }
    if sync_result is not None:
        result["sync_result"] = sync_result
    return result


def _api_target_commodities(
    api_commodities: list[dict[str, Any]], config: dict[str, Any]
) -> list[str]:
    configured = {
        market_crop_name(item["name"])
        for item in config["commodities"]
        if market_crop_name(item["name"]) is not None
    }
    return list(
        dict.fromkeys(
            name.strip()
            for item in api_commodities
            if isinstance((name := item.get("commodity")), str)
            and name.strip()
            and market_crop_name(name) in configured
        )
    )


def _crop_diagnostics(
    config: dict[str, Any],
    available_names: list[str],
    latest_records: list[dict[str, Any]],
    historical_records: list[dict[str, Any]],
    stored_records: list[dict[str, Any]],
    *,
    today: date,
) -> list[dict[str, Any]]:
    api_names = {
        market_crop_name(name): name
        for name in available_names
        if market_crop_name(name) is not None
    }
    window_start = today - timedelta(days=29)
    checks = []
    for item in config["commodities"]:
        crop = market_crop_name(item["name"]) or item["name"]
        api_name = api_names.get(market_crop_name(item["name"]))
        latest_crop_records = [
            row for row in latest_records if row["crop"] == crop
        ]
        latest_exists = bool(latest_crop_records)
        latest_record_date = max(
            (row["arrival_date"] for row in latest_crop_records),
            default=None,
        )
        latest_window_exists = any(
            row["crop"] == crop
            and window_start.isoformat() <= row["arrival_date"] <= today.isoformat()
            for row in latest_records
        )
        historical_api_exists = any(
            row["crop"] == crop
            and window_start.isoformat() <= row["arrival_date"] <= today.isoformat()
            for row in historical_records
        )
        historical_stored_exists = any(
            row["crop"] == crop
            and window_start.isoformat() <= row["arrival_date"] <= today.isoformat()
            for row in stored_records
        )
        checks.append(
            {
                "configured_crop": item["name"],
                "api_commodity_name": api_name,
                "commodity_listed": api_name is not None,
                "latest_day_record_exists": latest_exists,
                "latest_record_date": latest_record_date,
                "historical_record_exists_30d": (
                    historical_api_exists or historical_stored_exists or latest_window_exists
                ),
                "historical_record_source": (
                    "Dharun API (30-day lookup)"
                    if historical_api_exists
                    else "Dharun latest response"
                    if latest_window_exists
                    else "stored records"
                    if historical_stored_exists
                    else "none"
                ),
            }
        )
    return checks


def _no_data_reason(
    *,
    config: dict[str, Any],
    available_names: list[str],
    latest_records: list[dict[str, Any]],
    received_count: int,
    rejected_count: int,
) -> str | None:
    if latest_records:
        return None
    configured_names = [item["name"] for item in config["commodities"]]
    matching_names = [
        name
        for name in available_names
        if market_crop_name(name) in {
            market_crop_name(configured) for configured in configured_names
        }
    ]
    if not matching_names:
        returned = ", ".join(available_names) if available_names else "no commodity names"
        return (
            f"Dharun connected and returned {returned}, but none match the "
            f"{len(configured_names)} configured crops ({', '.join(configured_names)}); "
            "the latest-price request returned no configured-crop records."
        )
    if received_count and rejected_count == received_count:
        return (
            f"Dharun returned {received_count} records for configured commodities, but all "
            "were rejected by strict state, district, crop, price, date, and market validation."
        )
    return (
        f"Dharun connected and listed {', '.join(matching_names)}, but returned no valid "
        "configured-crop records in the latest-price response."
    )


def _refresh_market_prices_unlocked(
    settings: MarketSettings | None = None,
    *,
    config_path: Path = DEFAULT_CONFIG_PATH,
    data_path: Path = DEFAULT_DATA_PATH,
    metadata_path: Path = DEFAULT_METADATA_PATH,
    now: datetime | None = None,
    client: DharunMandiClient | Any | None = None,
) -> dict[str, Any]:
    active_settings = settings or MarketSettings.from_sources()
    current_time = _utc_now(now)
    fetched_at = _iso_timestamp(current_time)
    config = load_market_config(config_path)
    market_config = config.get("markets", {})
    metadata = _read_metadata(metadata_path)
    metadata["last_attempted_at"] = fetched_at
    metadata["source"] = MARKET_SOURCE
    _write_metadata(metadata_path, metadata)

    active_client = client if client is not None else active_settings.create_client()
    connection_result = None
    available_names: list[str] = []
    latest_raw_records: list[dict[str, Any]] = []
    historical_raw_records: list[dict[str, Any]] = []
    try:
        commodity_response = active_client.fetch_mandi_commodities(state=config["state"])
        if not isinstance(commodity_response.get("data"), list):
            raise DharunAPIError("Dharun commodities response has invalid data.")
        connection_result = "connected"
        available_names = [
            row["commodity"].strip()
            for row in commodity_response["data"]
            if isinstance(row, dict)
            and isinstance(row.get("commodity"), str)
            and row["commodity"].strip()
        ]
        api_target_commodities = _api_target_commodities(
            commodity_response["data"], config
        )
        price_metas = []
        historical_metas = []
        district_queries: list[str] = []
        market_queries: list[dict[str, str]] = []
        for district in config["districts"] if api_target_commodities else []:
            query_names = DISTRICT_QUERY_NAMES.get(district, (district,))
            for api_district in query_names:
                district_queries.append(api_district)
                response = active_client.fetch_mandi_prices(
                    state=config["state"],
                    district=api_district,
                    limit=1000,
                )
                if not isinstance(response.get("data"), list):
                    raise DharunAPIError("Dharun mandi response has invalid data.")
                latest_raw_records.extend(response["data"])
                price_metas.append(
                    {"district_query": api_district, **response.get("meta", {})}
                )
            for market_name in market_config.get(district, []):
                for api_district in query_names:
                    market_queries.append(
                        {"district": api_district, "market": market_name}
                    )
                    response = active_client.fetch_mandi_prices(
                        state=config["state"],
                        district=api_district,
                        market=market_name,
                        limit=1000,
                    )
                    if not isinstance(response.get("data"), list):
                        raise DharunAPIError("Dharun mandi response has invalid data.")
                    latest_raw_records.extend(response["data"])
                    price_metas.append(
                        {
                            "district_query": api_district,
                            "market_query": market_name,
                            **response.get("meta", {}),
                        }
                    )

        existing = _read_records(data_path, config)
        latest_provider_metadata = {
            "commodity_response": commodity_response.get("meta", {}),
            "price_responses": price_metas,
        }
        latest_records, latest_stats = normalize_market_records(
            latest_raw_records,
            source=MARKET_SOURCE,
            fetched_at=fetched_at,
            allowed_districts=config["districts"],
            allowed_commodities=[item["name"] for item in config["commodities"]],
            default_price_unit="INR/quintal",
            expected_state=config["state"],
            source_metadata=latest_provider_metadata,
        )
        today = current_time.astimezone(ZoneInfo("Asia/Kolkata")).date()
        window_start = today - timedelta(days=29)
        district_history_lookback_days = int(
            config.get("district_history_lookback_days", 0)
        )
        market_history_lookback_days = int(
            config.get("market_history_lookback_days", 0)
        )
        district_history_checks: list[dict[str, Any]] = []
        for district in config["districts"]:
            district_has_records = any(
                row["district"] == district for row in [*latest_records, *existing]
            )
            if district_has_records:
                continue

            found_district_history = False
            for days_ago in range(1, district_history_lookback_days + 1):
                historical_date = (today - timedelta(days=days_ago)).isoformat()
                for api_district in DISTRICT_QUERY_NAMES.get(district, (district,)):
                    response = active_client.fetch_mandi_prices(
                        state=config["state"],
                        district=api_district,
                        date=historical_date,
                        limit=1000,
                    )
                    if not isinstance(response.get("data"), list):
                        raise DharunAPIError(
                            "Dharun historical district response has invalid data."
                        )
                    rows = response["data"]
                    historical_metas.append(
                        {
                            "district_query": api_district,
                            "date": historical_date,
                            **response.get("meta", {}),
                        }
                    )
                    if not rows:
                        continue
                    checked, _ = normalize_market_records(
                        rows,
                        source=MARKET_SOURCE,
                        fetched_at=fetched_at,
                        allowed_districts=config["districts"],
                        allowed_commodities=[
                            item["name"] for item in config["commodities"]
                        ],
                        default_price_unit="INR/quintal",
                        expected_state=config["state"],
                        source_metadata=latest_provider_metadata,
                    )
                    if not any(row["district"] == district for row in checked):
                        continue
                    historical_raw_records.extend(rows)
                    district_history_checks.append(
                        {
                            "district": district,
                            "status": "Historical records found",
                            "date": historical_date,
                            "record_count": sum(
                                row["district"] == district for row in checked
                            ),
                            "provider_district_query": api_district,
                        }
                    )
                    found_district_history = True
                    break
                if found_district_history:
                    break
            if not found_district_history:
                district_history_checks.append(
                    {
                        "district": district,
                        "status": "No records in lookback window",
                        "date": None,
                        "record_count": 0,
                        "provider_district_query": None,
                    }
                )

        market_history_checks: list[dict[str, Any]] = []
        if market_history_lookback_days:
            previously_observed_records, _ = normalize_market_records(
                historical_raw_records,
                source=MARKET_SOURCE,
                fetched_at=fetched_at,
                allowed_districts=config["districts"],
                allowed_commodities=[
                    item["name"] for item in config["commodities"]
                ],
                default_price_unit="INR/quintal",
                expected_state=config["state"],
                source_metadata=latest_provider_metadata,
            )
            for district, market_names in market_config.items():
                api_district_names = DISTRICT_QUERY_NAMES.get(district, (district,))
                observed_records = [
                    *latest_records,
                    *existing,
                    *previously_observed_records,
                ]
                for market_name in market_names:
                    market_key = market_name.casefold()
                    market_has_records = any(
                        row["district"] == district
                        and market_key in row["market"].casefold()
                        for row in observed_records
                    )
                    if market_has_records:
                        continue

                    found_market_history = False
                    for days_ago in range(1, market_history_lookback_days + 1):
                        historical_date = (today - timedelta(days=days_ago)).isoformat()
                        for api_district in api_district_names:
                            response = active_client.fetch_mandi_prices(
                                state=config["state"],
                                district=api_district,
                                market=market_name,
                                date=historical_date,
                                limit=1000,
                            )
                            if not isinstance(response.get("data"), list):
                                raise DharunAPIError(
                                    "Dharun historical market response has invalid data."
                                )
                            rows = response["data"]
                            historical_metas.append(
                                {
                                    "district_query": api_district,
                                    "market_query": market_name,
                                    "date": historical_date,
                                    **response.get("meta", {}),
                                }
                            )
                            if not rows:
                                continue
                            checked, _ = normalize_market_records(
                                rows,
                                source=MARKET_SOURCE,
                                fetched_at=fetched_at,
                                allowed_districts=config["districts"],
                                allowed_commodities=[
                                    item["name"] for item in config["commodities"]
                                ],
                                default_price_unit="INR/quintal",
                                expected_state=config["state"],
                                source_metadata=latest_provider_metadata,
                            )
                            market_records = [
                                row
                                for row in checked
                                if row["district"] == district
                                and market_key in row["market"].casefold()
                            ]
                            if not market_records:
                                continue
                            historical_raw_records.extend(rows)
                            previously_observed_records.extend(market_records)
                            market_history_checks.append(
                                {
                                    "district": district,
                                    "market_query": market_name,
                                    "status": "Historical records found",
                                    "date": historical_date,
                                    "record_count": len(market_records),
                                    "markets_returned": sorted(
                                        {row["market"] for row in market_records},
                                        key=str.casefold,
                                    ),
                                }
                            )
                            found_market_history = True
                            break
                        if found_market_history:
                            break
                    if not found_market_history:
                        market_history_checks.append(
                            {
                                "district": district,
                                "market_query": market_name,
                                "status": "No records in lookback window",
                                "date": None,
                                "record_count": 0,
                                "markets_returned": [],
                            }
                        )

        api_names_by_crop = {
            market_crop_name(name): name
            for name in available_names
            if market_crop_name(name) is not None
        }
        for item in (
            config["commodities"]
            if config.get("historical_lookup_enabled", True)
            else []
        ):
            crop = market_crop_name(item["name"]) or item["name"]
            has_recent_record = any(
                row["crop"] == crop
                and window_start.isoformat()
                <= row["arrival_date"]
                <= today.isoformat()
                for row in [*latest_records, *existing]
            )
            api_name = api_names_by_crop.get(market_crop_name(item["name"]))
            if has_recent_record or api_name is None:
                continue
            for days_ago in range(1, 30):
                historical_date = (today - timedelta(days=days_ago)).isoformat()
                response = active_client.fetch_mandi_prices(
                    state=config["state"],
                    commodity=api_name,
                    date=historical_date,
                    limit=1000,
                )
                if not isinstance(response.get("data"), list):
                    raise DharunAPIError("Dharun historical mandi response has invalid data.")
                rows = response["data"]
                historical_raw_records.extend(rows)
                historical_metas.append(response.get("meta", {}))
                if rows:
                    checked, _ = normalize_market_records(
                        rows,
                        source=MARKET_SOURCE,
                        fetched_at=fetched_at,
                        allowed_districts=config["districts"],
                        allowed_commodities=[item["name"] for item in config["commodities"]],
                        default_price_unit="INR/quintal",
                        expected_state=config["state"],
                        source_metadata=latest_provider_metadata,
                    )
                    if checked:
                        break

        raw_records = [*latest_raw_records, *historical_raw_records]
        provider_metadata = {
            "commodity_response": commodity_response.get("meta", {}),
            "price_responses": price_metas,
            "historical_responses": historical_metas,
            "historical_lookup_window_days": 30,
            "historical_lookup_enabled": config.get("historical_lookup_enabled", True),
            "district_history_lookback_days": district_history_lookback_days,
            "market_history_lookback_days": market_history_lookback_days,
        }
        records, stats = normalize_market_records(
            raw_records,
            source=MARKET_SOURCE,
            fetched_at=fetched_at,
            allowed_districts=config["districts"],
            allowed_commodities=[item["name"] for item in config["commodities"]],
            default_price_unit="INR/quintal",
            expected_state=config["state"],
            source_metadata=provider_metadata,
        )
        historical_records, _ = normalize_market_records(
            historical_raw_records,
            source=MARKET_SOURCE,
            fetched_at=fetched_at,
            allowed_districts=config["districts"],
            allowed_commodities=[item["name"] for item in config["commodities"]],
            default_price_unit="INR/quintal",
            expected_state=config["state"],
            source_metadata=provider_metadata,
        )
        merged, changed_count = _merge_records(existing, records)
        if records:
            _write_records(data_path, merged)
        crop_checks = _crop_diagnostics(
            config,
            available_names,
            latest_records,
            historical_records,
            existing,
            today=today,
        )
        latest_day_available = any(
            check["latest_day_record_exists"] for check in crop_checks
        )
        no_data_reason = _no_data_reason(
            config=config,
            available_names=available_names,
            latest_records=latest_records,
            received_count=len(latest_raw_records),
            rejected_count=latest_stats["invalid_count"],
        )
        status_before_refresh = _snapshot(
            merged,
            {**metadata, "last_successful_sync_at": fetched_at},
            now=current_time,
            settings=active_settings,
        )
        diagnostics = {
            "api_connection_result": connection_result,
            "available_commodities": available_names,
            "requested_commodity_count": len(config["commodities"]),
            "requested_district_count": len(config["districts"]),
            "district_queries": district_queries,
            "market_queries": market_queries,
            "district_history_checks": district_history_checks,
            "market_history_checks": market_history_checks,
            "received_record_count": stats["received_count"],
            "valid_record_count": stats["valid_count"],
            "rejected_record_count": stats["invalid_count"],
            "duplicate_record_count": stats["duplicate_count"],
            "stored_record_count": len(merged),
            "district_coverage": [
                {
                    "district": district,
                    "valid_latest_records": sum(
                        row["district"] == district for row in latest_records
                    ),
                    "markets_with_prices": len(
                        {
                            row["market"]
                            for row in latest_records
                            if row["district"] == district
                        }
                    ),
                    "latest_observation_date": max(
                        (
                            row["arrival_date"]
                            for row in latest_records
                            if row["district"] == district
                        ),
                        default=None,
                    ),
                    "status": (
                        "Available"
                        if any(row["district"] == district for row in latest_records)
                        else "No valid records in latest response"
                    ),
                }
                for district in config["districts"]
            ],
            "no_data_reason": no_data_reason,
            "configured_crop_checks": crop_checks,
        }
        availability_status = (
            "API_CONNECTED_DATA_AVAILABLE"
            if latest_day_available
            else "STORED_DATA_STALE"
            if merged and status_before_refresh["freshness"] == "STALE"
            else "API_CONNECTED_NO_MATCHING_DATA"
        )
        metadata.update(
            {
                "last_successful_sync_at": fetched_at,
                "last_error": None,
                "source": MARKET_SOURCE,
                "source_metadata": provider_metadata,
                "api_connection_result": connection_result,
                "availability_status": availability_status,
                "no_data_reason": no_data_reason,
                "diagnostics": diagnostics,
                "available_commodities": available_names,
                "stats": stats,
            }
        )
        _write_metadata(metadata_path, metadata)
        result = {
            "new_or_updated_count": changed_count,
            "received_count": stats["received_count"],
            "valid_count": stats["valid_count"],
            "invalid_count": stats["invalid_count"],
            "duplicate_count": stats["duplicate_count"],
            "total_stored_count": len(merged),
            "stored_count": len(merged),
            "rejected_count": stats["invalid_count"],
        }
        return _snapshot(
            merged,
            metadata,
            now=current_time,
            settings=active_settings,
            sync_result=result,
        )
    except (DharunAPIError, MarketCacheError, OSError, ValueError, TypeError, KeyError) as error:
        message = str(error)
        if not isinstance(error, DharunAPIError):
            LOGGER.warning("Dharun market sync failed: %s", message)
        if isinstance(error, DharunAPIError) and error.is_unreachable:
            connection_result = "unreachable"
        elif connection_result is None:
            connection_result = "error"
        metadata["last_failed_sync_attempt"] = fetched_at
        metadata["last_error"] = message
        metadata["last_failed_error"] = message
        try:
            existing = _read_records(data_path, config)
        except MarketCacheError as cache_error:
            message = f"{message} Existing market CSV was preserved but could not be read: {cache_error}"
            existing = []
        failed_status = (
            "API_UNREACHABLE" if connection_result == "unreachable" else "API_ERROR"
        )
        today = current_time.astimezone(ZoneInfo("Asia/Kolkata")).date()
        failed_latest_records, failed_stats = normalize_market_records(
            latest_raw_records,
            source=MARKET_SOURCE,
            fetched_at=fetched_at,
            allowed_districts=config["districts"],
            allowed_commodities=[item["name"] for item in config["commodities"]],
            default_price_unit="INR/quintal",
            expected_state=config["state"],
        )
        failed_historical_records, _ = normalize_market_records(
            historical_raw_records,
            source=MARKET_SOURCE,
            fetched_at=fetched_at,
            allowed_districts=config["districts"],
            allowed_commodities=[item["name"] for item in config["commodities"]],
            default_price_unit="INR/quintal",
            expected_state=config["state"],
        )
        failure_diagnostics = {
            "api_connection_result": connection_result,
            "available_commodities": available_names,
            "requested_commodity_count": len(config["commodities"]),
            "requested_district_count": len(config["districts"]),
            "received_record_count": len(latest_raw_records) + len(historical_raw_records),
            "valid_record_count": failed_stats["valid_count"],
            "rejected_record_count": failed_stats["invalid_count"],
            "stored_record_count": len(existing),
            "no_data_reason": message,
            "configured_crop_checks": _crop_diagnostics(
                config,
                available_names,
                failed_latest_records,
                failed_historical_records,
                existing,
                today=today,
            ),
        }
        snapshot = _snapshot(
            existing,
            metadata,
            now=current_time,
            settings=active_settings,
            error=message,
        )
        if existing and snapshot["freshness"] == "STALE":
            failed_status = "STORED_DATA_STALE"
        metadata["api_connection_result"] = connection_result
        metadata["availability_status"] = failed_status
        metadata["no_data_reason"] = message
        metadata["diagnostics"] = failure_diagnostics
        try:
            _write_metadata(metadata_path, metadata)
        except (MarketCacheError, OSError) as metadata_error:
            message = f"{message} Sync metadata could not be saved: {metadata_error}"
        return _snapshot(
            existing,
            metadata,
            now=current_time,
            settings=active_settings,
            error=message,
        )


def refresh_market_prices(
    settings: MarketSettings | None = None,
    *,
    config_path: Path = DEFAULT_CONFIG_PATH,
    data_path: Path = DEFAULT_DATA_PATH,
    metadata_path: Path = DEFAULT_METADATA_PATH,
    now: datetime | None = None,
    client: DharunMandiClient | Any | None = None,
) -> dict[str, Any]:
    active_settings = settings or MarketSettings.from_sources()
    current_time = _utc_now(now)
    if not _SYNC_LOCK.acquire(blocking=False):
        config = load_market_config(config_path)
        metadata = _read_metadata(metadata_path)
        records = _read_records(data_path, config)
        return {
            **_snapshot(
                records,
                metadata,
                now=current_time,
                settings=active_settings,
                error="A market sync is already running; wait for it to finish.",
            ),
            "sync_in_progress": True,
        }
    try:
        return _refresh_market_prices_unlocked(
            active_settings,
            config_path=config_path,
            data_path=data_path,
            metadata_path=metadata_path,
            now=current_time,
            client=client,
        )
    finally:
        _SYNC_LOCK.release()


def get_market_snapshot(
    settings: MarketSettings | None = None,
    *,
    config_path: Path = DEFAULT_CONFIG_PATH,
    data_path: Path = DEFAULT_DATA_PATH,
    metadata_path: Path = DEFAULT_METADATA_PATH,
    force_refresh: bool = False,
    auto_refresh: bool = True,
    now: datetime | None = None,
    client: DharunMandiClient | Any | None = None,
) -> dict[str, Any]:
    active_settings = settings or MarketSettings.from_sources()
    current_time = _utc_now(now)
    config = load_market_config(config_path)
    metadata = _read_metadata(metadata_path)
    records = _read_records(data_path, config)
    last_attempt = _parse_timestamp(metadata.get("last_attempted_at"))
    due = last_attempt is None or (
        current_time - last_attempt
    ).total_seconds() >= active_settings.cache_ttl_seconds
    if force_refresh or (auto_refresh and due):
        return refresh_market_prices(
            active_settings,
            config_path=config_path,
            data_path=data_path,
            metadata_path=metadata_path,
            now=current_time,
            client=client,
        )
    return _snapshot(records, metadata, now=current_time, settings=active_settings)


def get_market_prices(
    *,
    state: str | None = None,
    district: str | None = None,
    market: str | None = None,
    commodity: str | None = None,
    arrival_date: str | None = None,
    data_path: Path = DEFAULT_DATA_PATH,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> list[dict[str, Any]]:
    config = load_market_config(config_path)
    records = _read_records(data_path, config)
    canonical = market_crop_name(commodity) if commodity else None
    return [
        row
        for row in records
        if (state is None or row["state"].casefold() == state.casefold())
        and (district is None or row["district"].casefold() == district.casefold())
        and (market is None or row["market"].casefold() == market.casefold())
        and (commodity is None or row["crop"] == canonical)
        and (
            arrival_date is None
            or (row.get("arrival_date") or row["date"]) == arrival_date
        )
    ]


def get_available_crops_by_district(
    district: str | None,
    *,
    records: list[dict[str, Any]] | None = None,
    data_path: Path = DEFAULT_DATA_PATH,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> list[str]:
    """Return unique crops with valid positive mandi prices in one district.

    By default this reads the validated local Dharun cache. Callers with an
    already-loaded market snapshot may pass its records to avoid another read.
    Stored historical observations remain eligible and are not discarded just
    because a crop is absent from the latest provider response.
    """
    if not isinstance(district, str) or not district.strip():
        return []

    config = load_market_config(config_path)
    selected_district = canonical_district(district, config["districts"])
    if selected_district is None:
        return []

    if records is None:
        candidate_records = _read_records(data_path, config)
    else:
        candidate_records, _ = normalize_market_records(
            records,
            source=MARKET_SOURCE,
            fetched_at="",
            allowed_districts=config["districts"],
            allowed_commodities=[item["name"] for item in config["commodities"]],
            default_price_unit="INR/quintal",
            expected_state=config["state"],
        )

    available: dict[str, str] = {}
    selected_key = selected_district.casefold()
    for record in candidate_records:
        if str(record.get("district", "")).strip().casefold() != selected_key:
            continue

        crop_value = record.get("crop") or record.get("commodity")
        crop = market_crop_name(crop_value)
        if crop is None:
            continue
        crop = re.sub(r"\s+", " ", crop).strip()
        if not crop:
            continue

        price_value = record.get("modal_price_inr_per_quintal")
        if price_value is None:
            price_value = record.get("modal_price")
        if isinstance(price_value, bool):
            continue
        try:
            price = float(price_value)
        except (TypeError, ValueError, OverflowError):
            continue
        if not isfinite(price) or price <= 0:
            continue

        available.setdefault(crop.casefold(), crop)

    return sorted(available.values(), key=str.casefold)


def get_latest_market_price(
    commodity: str,
    *,
    state: str | None = None,
    district: str | None = None,
    market: str | None = None,
    data_path: Path = DEFAULT_DATA_PATH,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> dict[str, Any] | None:
    return latest_market_quote(
        get_market_prices(
            state=state,
            district=district,
            market=market,
            commodity=commodity,
            data_path=data_path,
            config_path=config_path,
        ),
        commodity,
    )


def get_market_history(
    commodity: str | None = None,
    *,
    state: str | None = None,
    district: str | None = None,
    market: str | None = None,
    data_path: Path = DEFAULT_DATA_PATH,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> list[dict[str, Any]]:
    return get_market_prices(
        state=state,
        district=district,
        market=market,
        commodity=commodity,
        data_path=data_path,
        config_path=config_path,
    )


def get_available_commodities(
    *,
    settings: MarketSettings | None = None,
    state: str = "Madhya Pradesh",
    refresh: bool = False,
    metadata_path: Path = DEFAULT_METADATA_PATH,
    client: DharunMandiClient | Any | None = None,
) -> list[str]:
    metadata = _read_metadata(metadata_path)
    cached = metadata.get("available_commodities")
    if not refresh and isinstance(cached, list):
        return [str(value) for value in cached if isinstance(value, str)]
    active_client = client or (settings or MarketSettings.from_sources()).create_client()
    response = active_client.fetch_mandi_commodities(state=state)
    return [
        row["commodity"]
        for row in response["data"]
        if isinstance(row.get("commodity"), str) and row["commodity"].strip()
    ]


def discover_dharun_commodities(
    *,
    settings: MarketSettings | None = None,
    state: str = "Madhya Pradesh",
    client: DharunMandiClient | Any | None = None,
) -> dict[str, Any]:
    active_client = client or (settings or MarketSettings.from_sources()).create_client()
    response = active_client.fetch_mandi_commodities(state=state)
    commodities = []
    for item in response["data"]:
        name = item.get("commodity")
        if not isinstance(name, str) or not name.strip():
            continue
        reported_market_count = next(
            (
                item[key]
                for key in ("market_count", "markets_count", "marketCount", "marketsCount")
                if isinstance(item.get(key), int) and not isinstance(item[key], bool)
            ),
            None,
        )
        if reported_market_count is None and isinstance(item.get("markets"), list):
            reported_market_count = len(item["markets"])
        commodities.append(
            {
                "commodity": name.strip(),
                "reported_market_count": reported_market_count,
                "provider_record": dict(item),
            }
        )
    return {
        "state": state,
        "commodities": commodities,
        "source_metadata": response.get("meta", {}),
    }


def get_available_markets(
    *,
    state: str | None = None,
    district: str | None = None,
    commodity: str | None = None,
    data_path: Path = DEFAULT_DATA_PATH,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> list[str]:
    return sorted(
        {
            row["market"]
            for row in get_market_prices(
                state=state,
                district=district,
                commodity=commodity,
                data_path=data_path,
                config_path=config_path,
            )
        },
        key=str.casefold,
    )


def get_market_comparison(
    commodity: str,
    *,
    state: str | None = None,
    district: str | None = None,
    data_path: Path = DEFAULT_DATA_PATH,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> dict[str, Any]:
    records = get_market_prices(
        state=state,
        district=district,
        commodity=commodity,
        data_path=data_path,
        config_path=config_path,
    )
    prices = [float(row["modal_price_inr_per_quintal"]) for row in records]
    return {
        "commodity": market_crop_name(commodity),
        "record_count": len(records),
        "markets": sorted({row["market"] for row in records}, key=str.casefold),
        "lowest_modal_price_inr_per_quintal": min(prices) if prices else None,
        "highest_modal_price_inr_per_quintal": max(prices) if prices else None,
        "latest": max(records, key=lambda row: row["arrival_date"], default=None),
    }


def compare_mandi_price_with_msp(
    crop: str,
    modal_price: float,
    *,
    season: str,
    marketing_year: str,
    msp_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    if not season.strip() or not marketing_year.strip():
        return None
    price = float(modal_price)
    if not isfinite(price) or price < 0:
        raise ValueError("Mandi modal price must be finite and non-negative.")
    records = msp_records if msp_records is not None else load_msp_records()
    reference = get_msp_reference(crop, records)
    if (
        reference is None
        or str(reference.get("season", "")).casefold() != season.casefold()
        or str(reference.get("marketing_year", "")) != marketing_year
    ):
        reference = next(
            (
                record
                for record in records
                if canonical_crop(record.get("crop")) == canonical_crop(crop)
                and str(record.get("season", "")).casefold() == season.casefold()
                and str(record.get("marketing_year", "")) == marketing_year
                and record.get("verification_status") == "verified"
            ),
            None,
        )
    if reference is None:
        return None
    msp_value = float(reference["value_inr_per_quintal"])
    if msp_value <= 0:
        return None
    return {
        "reference": reference,
        "modal_price_inr_per_quintal": price,
        "msp_inr_per_quintal": msp_value,
        "difference_inr_per_quintal": price - msp_value,
        "difference_percentage": (price - msp_value) / msp_value * 100,
    }


def get_market_data_status(
    settings: MarketSettings | None = None,
    **snapshot_options: Any,
) -> dict[str, Any]:
    snapshot = get_market_snapshot(settings, **snapshot_options)
    return {
        "status": snapshot["status"],
        "availability_status": snapshot["availability_status"],
        "freshness": snapshot["freshness"],
        "api_connection_result": snapshot["api_connection_result"],
        "diagnostics": snapshot["diagnostics"],
        "no_data_reason": snapshot["no_data_reason"],
        "latest_observation_date": snapshot["latest_observation_date"],
        "fetched_at": snapshot["fetched_at"],
        "last_successful_sync_at": snapshot["last_successful_sync_at"],
        "last_failed_sync_attempt": snapshot["last_failed_sync_attempt"],
        "last_failed_error": snapshot["last_failed_error"],
        "error": snapshot["error"],
        "record_count": len(snapshot["records"]),
    }


def latest_market_quote(
    records: list[dict[str, Any]],
    crop: str,
    *,
    district: str | None = None,
    market: str | None = None,
) -> dict[str, Any] | None:
    canonical = market_crop_name(crop)
    matches = [
        row
        for row in records
        if market_crop_name(row.get("commodity") or row.get("crop")) == canonical
        and canonical is not None
        and (district is None or row.get("district", "").casefold() == district.casefold())
        and (market is None or row.get("market", "").casefold() == market.casefold())
    ]
    return max(
        matches,
        key=lambda row: (
            str(row.get("arrival_date") or row.get("date", "")),
            str(row.get("market", "")).casefold(),
        ),
        default=None,
    )
