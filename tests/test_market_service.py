from __future__ import annotations

from datetime import datetime, timezone
import csv
import json

from krishimitra.modules.dharun_mandi_client import DharunAPIError
from krishimitra.modules.market_service import (
    MarketSettings,
    _SYNC_LOCK,
    compare_mandi_price_with_msp,
    get_available_commodities,
    get_available_crops_by_district,
    get_available_markets,
    get_market_comparison,
    get_market_history,
    get_market_snapshot,
    refresh_market_prices,
)
from krishimitra.modules.msp import load_msp_records


CONFIG = {
    "state": "Madhya Pradesh",
    "districts": ["Indore", "Ujjain", "Dewas"],
    "commodities": [
        {"name": "Soybean"},
        {"name": "Wheat"},
        {"name": "Gram"},
        {"name": "Garlic"},
    ],
}
SOURCE = {
    "name": "Current daily price of various commodities from various markets (Mandi)",
    "url": "https://www.data.gov.in/resource/example",
}


class FakeClient:
    def __init__(self, names=None, rows=None, error=None, historical_rows=None):
        self.names = names if names is not None else []
        self.rows = rows if rows is not None else {}
        self.error = error
        self.historical_rows = historical_rows if historical_rows is not None else {}
        self.commodity_calls = []
        self.price_calls = []

    def fetch_mandi_commodities(self, *, state):
        self.commodity_calls.append(state)
        if self.error:
            raise self.error
        return {
            "data": [{"commodity": name} for name in self.names],
            "meta": {"source": SOURCE, "retrieved": "2026-12-30T03:57:04Z"},
        }

    def fetch_mandi_prices(self, **params):
        self.price_calls.append(params)
        if self.error:
            raise self.error
        if "date" in params:
            return {
                "data": self.historical_rows.get(params["commodity"], []),
                "meta": {"source": SOURCE},
            }
        if "commodity" in params:
            rows = self.rows.get(params["commodity"], [])
        else:
            rows = [row for values in self.rows.values() for row in values]
            if params.get("district"):
                rows = [
                    row
                    for row in rows
                    if str(row.get("district", "")).casefold()
                    == params["district"].casefold()
                ]
            if params.get("market"):
                rows = [
                    row
                    for row in rows
                    if params["market"].casefold()
                    in str(row.get("market", "")).casefold()
                ]
        return {
            "data": rows,
            "meta": {"source": SOURCE},
        }


def _paths(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(CONFIG), encoding="utf-8")
    return config_path, tmp_path / "mandi_prices.csv", tmp_path / "sync_metadata.json"


def _settings(**values):
    defaults = {
        "MARKET_CACHE_TTL": "3600",
        "MARKET_STALE_THRESHOLD_HOURS": "48",
        "MARKET_MAX_RETRIES": "0",
    }
    defaults.update(values)
    return MarketSettings.from_sources(environment=defaults)


def _row(
    *,
    commodity="Soyabean",
    date="2026-12-30",
    district="Indore",
    market="Market A",
    variety="Yellow",
    grade="FAQ",
    modal_price=5700,
):
    return {
        "state": "Madhya Pradesh",
        "district": district,
        "market": market,
        "commodity": commodity,
        "variety": variety,
        "grade": grade,
        "date": date,
        "min_price": modal_price - 100,
        "max_price": modal_price + 100,
        "modal_price": modal_price,
    }


def test_refresh_validates_api_names_and_persists_auditable_dharun_rows(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    client = FakeClient(
        names=["Soyabean", "Cotton"],
        rows={"Soyabean": [_row()]},
    )
    now = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
    snapshot = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=now,
        client=client,
    )

    assert client.commodity_calls == ["Madhya Pradesh"]
    assert client.price_calls == [
        {"state": "Madhya Pradesh", "district": district, "limit": 1000}
        for district in CONFIG["districts"]
    ]
    assert snapshot["status"] == "API_CONNECTED_DATA_AVAILABLE"
    assert snapshot["api_connection_result"] == "connected"
    assert snapshot["records"][0]["crop"] == "Soybean"
    assert snapshot["records"][0]["modal_price_inr_per_quintal"] == 5700
    assert snapshot["records"][0]["source_values"]["commodity"] == "Soyabean"
    assert snapshot["records"][0]["source_metadata"]["provider_metadata"]["commodity_response"]["source"] == SOURCE
    assert snapshot["sync_result"]["new_or_updated_count"] == 1
    with data_path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 1
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert metadata["source"] == "Dharun India API"
    assert metadata["last_successful_sync_at"] == "2026-12-30T12:00:00Z"


def test_latest_api_commodity_list_is_checked_before_price_calls(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    client = FakeClient(names=["Cotton", "dried mango"])
    snapshot = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        client=client,
    )
    assert client.price_calls == []
    assert snapshot["status"] == "API_CONNECTED_NO_MATCHING_DATA"
    assert snapshot["records"] == []
    assert snapshot["available_commodities"] == ["Cotton", "dried mango"]
    assert snapshot["diagnostics"]["requested_commodity_count"] == 4
    assert snapshot["diagnostics"]["requested_district_count"] == 3
    assert snapshot["diagnostics"]["configured_crop_checks"][0] == {
        "configured_crop": "Soybean",
        "api_commodity_name": None,
        "commodity_listed": False,
        "latest_day_record_exists": False,
        "latest_record_date": None,
        "historical_record_exists_30d": False,
        "historical_record_source": "none",
    }
    assert get_available_crops_by_district(
        "Indore", records=snapshot["records"], config_path=config_path
    ) == []
    assert "Cotton, dried mango" in snapshot["no_data_reason"]
    assert not data_path.exists()
    assert not data_path.exists()


def test_empty_success_does_not_overwrite_historical_records(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    initial = FakeClient(names=["Soyabean"], rows={"Soyabean": [_row(date="2026-12-29")]})
    first = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 29, 12, tzinfo=timezone.utc),
        client=initial,
    )
    second = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        client=FakeClient(names=["Cotton"]),
    )
    assert second["records"] == first["records"]
    assert second["sync_result"]["new_or_updated_count"] == 0
    assert second["fetched_at"] == "2026-12-30T12:00:00Z"
    assert second["last_successful_sync_at"] == "2026-12-30T12:00:00Z"
    assert len(get_market_history("Soybean", data_path=data_path, config_path=config_path)) == 1


def test_failed_sync_keeps_valid_history_and_records_failure_metadata(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    original = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 29, 12, tzinfo=timezone.utc),
        client=FakeClient(names=["Soybean"], rows={"Soybean": [_row(date="2026-12-29")]}),
    )
    failed = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        client=FakeClient(error=DharunAPIError("Dharun rate limit reached (HTTP 429).")),
    )
    assert failed["records"] == original["records"]
    assert failed["status"] == "API_ERROR"
    assert failed["error"] == "Dharun rate limit reached (HTTP 429)."
    assert failed["last_successful_sync_at"] == "2026-12-29T12:00:00Z"
    assert failed["last_failed_sync_attempt"] == "2026-12-30T12:00:00Z"
    assert failed["last_failed_error"] == "Dharun rate limit reached (HTTP 429)."


def test_snapshot_cache_ttl_prevents_duplicate_automatic_requests(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    now = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
    client = FakeClient(names=["Soybean"], rows={"Soybean": [_row()]})
    first = get_market_snapshot(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=now,
        client=client,
    )
    second = get_market_snapshot(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=now,
        client=client,
    )
    assert first["records"] == second["records"]
    assert len(client.commodity_calls) == 1


def test_manual_refresh_always_calls_api_even_with_recent_sync(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    client = FakeClient(names=["Soybean"], rows={"Soybean": [_row()]})
    now = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
    for _ in range(2):
        refresh_market_prices(
            _settings(),
            config_path=config_path,
            data_path=data_path,
            metadata_path=metadata_path,
            now=now,
            client=client,
        )
    assert len(client.commodity_calls) == 2
    assert len(client.price_calls) == 2 * len(CONFIG["districts"])


def test_refresh_does_not_start_a_second_sync_while_one_is_running(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    client = FakeClient(names=["Soybean"], rows={"Soybean": [_row()]})
    assert _SYNC_LOCK.acquire(blocking=False)
    try:
        snapshot = refresh_market_prices(
            _settings(),
            config_path=config_path,
            data_path=data_path,
            metadata_path=metadata_path,
            client=client,
        )
    finally:
        _SYNC_LOCK.release()
    assert snapshot["sync_in_progress"] is True
    assert "already running" in snapshot["error"]
    assert client.commodity_calls == []


def test_stale_status_uses_mandi_report_date_not_recent_fetch_time(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    snapshot = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        client=FakeClient(names=["Soybean"], rows={"Soybean": [_row(date="2026-12-27")]}),
    )
    assert snapshot["fetched_at"] == "2026-12-30T12:00:00Z"
    assert snapshot["latest_observation_date"] == "2026-12-27"
    assert snapshot["status"] == "STORED_DATA_STALE"


def test_stale_cached_records_are_retained_after_dharun_becomes_unreachable(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    original = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 26, 12, tzinfo=timezone.utc),
        client=FakeClient(
            names=["Soybean"],
            rows={"Soybean": [_row(date="2026-12-26")]},
        ),
    )
    failed = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        client=FakeClient(
            error=DharunAPIError("Could not connect.", is_unreachable=True)
        ),
    )
    assert failed["records"] == original["records"]
    assert failed["status"] == "STORED_DATA_STALE"
    assert failed["diagnostics"]["stored_record_count"] == 1


def test_cached_snapshot_transitions_to_stale_after_freshness_window(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 26, 12, tzinfo=timezone.utc),
        client=FakeClient(
            names=["Soybean"],
            rows={"Soybean": [_row(date="2026-12-26")]},
        ),
    )
    snapshot = get_market_snapshot(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        auto_refresh=False,
    )
    assert snapshot["status"] == "STORED_DATA_STALE"
    assert snapshot["freshness"] == "STALE"


def test_corrupt_csv_is_preserved_and_refresh_reports_the_problem(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    data_path.write_text("corrupted market data", encoding="utf-8")
    client = FakeClient(names=["Soybean"], rows={"Soybean": [_row()]})
    result = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        client=client,
    )
    assert "CSV" in result["error"]
    assert data_path.read_text(encoding="utf-8") == "corrupted market data"


def test_market_filters_and_market_comparison_use_stored_dharun_data(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        client=FakeClient(
            names=["Soybean"],
            rows={
                "Soybean": [
                    _row(market="Market A", modal_price=5600),
                    _row(market="Market B", modal_price=5800, variety="Black"),
                ]
            },
        ),
    )
    assert get_available_markets(
        commodity="Soybean", data_path=data_path, config_path=config_path
    ) == ["Market A", "Market B"]
    comparison = get_market_comparison(
        "Soybean", data_path=data_path, config_path=config_path
    )
    assert comparison["record_count"] == 2
    assert comparison["lowest_modal_price_inr_per_quintal"] == 5600
    assert comparison["highest_modal_price_inr_per_quintal"] == 5800
    selected = get_market_history(
        "Soybean",
        district="Indore",
        market="Market A",
        data_path=data_path,
        config_path=config_path,
    )
    assert len(selected) == 1
    assert selected[0]["market"] == "Market A"


def test_available_crops_by_district_uses_valid_records_and_deduplicates_aliases():
    missing_price = _row(district="Indore", market="Missing", commodity="Garlic")
    missing_price.pop("modal_price")
    records = [
        _row(district="Indore", market="Market A", commodity="Soyabean"),
        _row(district="Indore", market="Market B", commodity="Soybean"),
        _row(district="Indore", market="Market C", commodity="Wheat"),
        _row(district="Ujjain", market="Market D", commodity="Gram"),
        _row(district="Indore", market="Zero", commodity="Garlic", modal_price=0),
        _row(district="Indore", market="Negative", commodity="Garlic", modal_price=-1),
        _row(district="Indore", market="NaN", commodity="Garlic", modal_price=float("nan")),
        {**_row(district="Indore", market="Null", commodity="Garlic"), "modal_price": None},
        missing_price,
        {**_row(district="Indore", market="Blank crop"), "commodity": "  "},
        {**_row(district="Indore", market="Invalid price"), "modal_price": "not-a-price"},
    ]

    assert get_available_crops_by_district("Indore", records=records) == [
        "Soybean",
        "Wheat",
    ]
    assert get_available_crops_by_district("Ujjain", records=records) == ["Gram"]
    assert get_available_crops_by_district("Dewas", records=records) == []
    assert get_available_crops_by_district("", records=records) == []


def test_crop_available_in_indore_is_not_fallback_for_khargone(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                **CONFIG,
                "districts": ["Indore", "Khargone"],
                "commodities": [{"name": "Soybean"}],
            }
        ),
        encoding="utf-8",
    )
    records = [_row(district="Indore", commodity="Soyabean")]

    assert get_available_crops_by_district(
        "Indore", records=records, config_path=config_path
    ) == ["Soybean"]
    assert get_available_crops_by_district(
        "Khargone", records=records, config_path=config_path
    ) == []


def test_available_crops_use_stored_records_when_api_is_unavailable(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    first = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        client=FakeClient(names=["Soyabean"], rows={"Soyabean": [_row()]}),
    )
    failed = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 13, tzinfo=timezone.utc),
        client=FakeClient(error=DharunAPIError("offline", is_unreachable=True)),
    )

    assert failed["records"] == first["records"]
    assert get_available_crops_by_district(
        "Indore", records=failed["records"]
    ) == ["Soybean"]
    assert get_available_crops_by_district("Ujjain", records=[]) == []


def test_available_commodities_returns_only_the_provider_list(tmp_path):
    metadata_path = tmp_path / "sync_metadata.json"
    metadata_path.write_text(
        json.dumps({"available_commodities": ["Cotton", "dried mango"]}),
        encoding="utf-8",
    )
    assert get_available_commodities(metadata_path=metadata_path) == [
        "Cotton",
        "dried mango",
    ]


def test_historical_crop_check_uses_documented_30_day_window(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    client = FakeClient(
        names=["Soyabean"],
        historical_rows={"Soyabean": [_row(date="2026-12-29")]},
    )
    snapshot = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        client=client,
    )
    soybean = snapshot["diagnostics"]["configured_crop_checks"][0]
    assert soybean["api_commodity_name"] == "Soyabean"
    assert soybean["commodity_listed"] is True
    assert soybean["latest_day_record_exists"] is False
    assert soybean["historical_record_exists_30d"] is True
    assert soybean["historical_record_source"] == "Dharun API (30-day lookup)"
    historical_call = next(call for call in client.price_calls if "date" in call)
    assert historical_call["date"] == "2026-12-29"
    assert snapshot["diagnostics"]["received_record_count"] == 1


def test_invalid_records_are_rejected_and_counted(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    invalid = _row()
    invalid["modal_price"] = 0
    snapshot = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        client=FakeClient(names=["Soyabean"], rows={"Soyabean": [invalid]}),
    )
    assert snapshot["status"] == "API_CONNECTED_NO_MATCHING_DATA"
    assert snapshot["records"] == []
    assert snapshot["diagnostics"]["received_record_count"] == 1
    assert snapshot["diagnostics"]["valid_record_count"] == 0
    assert snapshot["diagnostics"]["rejected_record_count"] == 1
    assert "strict state, district, crop, price, date, and market validation" in (
        snapshot["no_data_reason"]
    )


def test_unreachable_api_is_distinct_from_reachable_empty_response(tmp_path):
    config_path, data_path, metadata_path = _paths(tmp_path)
    snapshot = refresh_market_prices(
        _settings(),
        config_path=config_path,
        data_path=data_path,
        metadata_path=metadata_path,
        now=datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        client=FakeClient(error=DharunAPIError("Could not connect.", is_unreachable=True)),
    )
    assert snapshot["status"] == "API_UNREACHABLE"
    assert snapshot["api_connection_result"] == "unreachable"
    assert snapshot["diagnostics"]["received_record_count"] == 0


def test_all_commodity_discovery_preserves_provider_market_counts():
    class DiscoveryClient:
        def fetch_mandi_commodities(self, *, state):
            assert state == "Madhya Pradesh"
            return {
                "data": [
                    {"commodity": "Cotton", "market_count": 42},
                    {"commodity": "Dried mango", "markets": ["A", "B"]},
                ],
                "meta": {"source": SOURCE},
            }

    from krishimitra.modules.market_service import discover_dharun_commodities

    result = discover_dharun_commodities(client=DiscoveryClient())
    assert result["commodities"] == [
        {
            "commodity": "Cotton",
            "reported_market_count": 42,
            "provider_record": {"commodity": "Cotton", "market_count": 42},
        },
        {
            "commodity": "Dried mango",
            "reported_market_count": 2,
            "provider_record": {
                "commodity": "Dried mango",
                "markets": ["A", "B"],
            },
        },
    ]


def test_dharun_key_can_be_supplied_by_environment_or_streamlit_secrets():
    settings = MarketSettings.from_sources(
        environment={"DHARUN_API_KEY": "from-environment"},
        secrets={"DHARUN_API_KEY": "from-streamlit-secrets"},
    )
    assert settings.dharun_api_key == "from-streamlit-secrets"


def test_msp_comparison_requires_exact_verified_crop_season_and_year():
    msp_records = load_msp_records()
    result = compare_mandi_price_with_msp(
        "Soyabean",
        6000,
        season="Kharif",
        marketing_year="2026-27",
        msp_records=msp_records,
    )
    assert result["msp_inr_per_quintal"] == 5708
    assert result["difference_inr_per_quintal"] == 292
    assert result["difference_percentage"] == 292 / 5708 * 100
    assert (
        compare_mandi_price_with_msp(
            "Wheat",
            2600,
            season="Rabi",
            marketing_year="2026-27",
            msp_records=msp_records,
        )
        is None
    )
    assert (
        compare_mandi_price_with_msp(
            "Garlic",
            5000,
            season="Rabi",
            marketing_year="2026-27",
            msp_records=msp_records,
        )
        is None
    )
