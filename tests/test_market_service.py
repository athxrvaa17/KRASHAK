from datetime import datetime, timezone
import json

from krishimitra.modules.market_providers import MarketProviderError
from krishimitra.modules.market_service import (
    MarketCacheError,
    MarketSettings,
    get_market_snapshot,
)


CONFIG = {
    "state": "Madhya Pradesh",
    "districts": ["Indore"],
    "commodities": [{"name": "Wheat"}],
}


class FakeProvider:
    name = "Mock official provider"
    price_unit = "INR/quintal"

    def __init__(self, rows=None, error=None):
        self.rows = rows or []
        self.error = error
        self.calls = 0

    def fetch(self, config):
        self.calls += 1
        assert config["state"] == "Madhya Pradesh"
        if self.error:
            raise self.error
        return self.rows


def _config_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(CONFIG), encoding="utf-8")
    return path


def _settings(**overrides):
    values = {
        "MARKET_DATA_PROVIDER": "offline",
        "MARKET_CACHE_TTL_SECONDS": "300",
        "MARKET_STALE_THRESHOLD_HOURS": "1",
    }
    values.update(overrides)
    return MarketSettings.from_sources(environment=values)


def test_success_is_persisted_and_ttl_avoids_another_provider_call(tmp_path):
    provider = FakeProvider(
        rows=[
            {
                "date": "2026-11-14",
                "commodity": "Wheat",
                "district": "Indore",
                "market": "Provider market",
                "modal_price": 2600,
            }
        ]
    )
    now = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)
    cache_path = tmp_path / "latest.json"
    first = get_market_snapshot(
        _settings(),
        config_path=_config_file(tmp_path),
        cache_path=cache_path,
        now=now,
        provider=provider,
    )
    second = get_market_snapshot(
        _settings(),
        config_path=_config_file(tmp_path),
        cache_path=cache_path,
        now=now,
        provider=provider,
    )
    assert first["records"][0]["modal_price_inr_per_quintal"] == 2600
    assert first["status"] == "success"
    assert second["records"] == first["records"]
    assert provider.calls == 1
    assert cache_path.exists()


def test_failed_sync_keeps_last_successful_dataset_and_marks_staleness(tmp_path):
    cache_path = tmp_path / "latest.json"
    config_path = _config_file(tmp_path)
    now = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)
    good = FakeProvider(
        rows=[
            {
                "date": "2026-11-14",
                "commodity": "Wheat",
                "district": "Indore",
                "market": "Provider market",
                "modal_price": 2600,
            }
        ]
    )
    original = get_market_snapshot(
        _settings(),
        config_path=config_path,
        cache_path=cache_path,
        now=now,
        provider=good,
    )
    failing = FakeProvider(error=MarketProviderError("temporary provider outage"))
    later = now.replace(hour=14)
    result = get_market_snapshot(
        _settings(),
        config_path=config_path,
        cache_path=cache_path,
        now=later,
        force_refresh=True,
        provider=failing,
    )
    assert result["records"] == original["records"]
    assert result["source"] == original["source"]
    assert result["error"] == "temporary provider outage"
    assert result["stale"] is True
    assert json.loads(cache_path.read_text(encoding="utf-8"))["records"] == original["records"]


def test_old_provider_observations_are_stale_even_if_cache_was_just_fetched(tmp_path):
    provider = FakeProvider(
        rows=[
            {
                "date": "2026-11-12",
                "commodity": "Wheat",
                "district": "Indore",
                "market": "Provider market",
                "modal_price": 2600,
            }
        ]
    )
    result = get_market_snapshot(
        _settings(MARKET_STALE_THRESHOLD_HOURS="24"),
        config_path=_config_file(tmp_path),
        cache_path=tmp_path / "latest.json",
        now=datetime(2026, 11, 14, 12, tzinfo=timezone.utc),
        provider=provider,
    )
    assert result["age_seconds"] == 0
    assert result["latest_observation_date"] == "2026-11-12"
    assert result["stale"] is True


def test_missing_credentials_report_unavailable_without_network_calls(tmp_path):
    result = get_market_snapshot(
        _settings(MARKET_DATA_PROVIDER="auto"),
        config_path=_config_file(tmp_path),
        cache_path=tmp_path / "missing.json",
        now=datetime(2026, 11, 14, 12, tzinfo=timezone.utc),
    )
    assert result["status"] == "unavailable"
    assert result["records"] == []
    assert "DATA_GOV_IN_API_KEY" in result["error"]


def test_invalid_cache_is_reported_instead_of_silently_ignored(tmp_path):
    cache_path = tmp_path / "latest.json"
    cache_path.write_text("{invalid", encoding="utf-8")
    try:
        get_market_snapshot(
            _settings(),
            config_path=_config_file(tmp_path),
            cache_path=cache_path,
            now=datetime(2026, 11, 14, 12, tzinfo=timezone.utc),
        )
    except MarketCacheError as error:
        assert "Could not read cached market data" in str(error)
    else:
        raise AssertionError("Invalid cache must be reported.")


def test_unusable_provider_rows_do_not_replace_last_success(tmp_path):
    cache_path = tmp_path / "latest.json"
    config_path = _config_file(tmp_path)
    now = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)
    good = FakeProvider(
        rows=[
            {
                "date": "2026-11-14",
                "commodity": "Wheat",
                "district": "Indore",
                "market": "Provider market",
                "modal_price": 2600,
            }
        ]
    )
    original = get_market_snapshot(
        _settings(),
        config_path=config_path,
        cache_path=cache_path,
        now=now,
        provider=good,
    )
    invalid = FakeProvider(
        rows=[
            {
                "date": "2026-11-14",
                "commodity": "Wheat",
                "district": "Indore",
                "market": "Provider market",
                "modal_price": 2600,
                "price_unit": "INR/kg",
            }
        ]
    )
    result = get_market_snapshot(
        _settings(),
        config_path=config_path,
        cache_path=cache_path,
        now=now,
        force_refresh=True,
        provider=invalid,
    )
    assert result["records"] == original["records"]
    assert "none passed market normalization" in result["error"]


def test_streamlit_secrets_override_environment_and_auto_select_provider():
    settings = MarketSettings.from_sources(
        environment={
            "MARKET_DATA_PROVIDER": "auto",
            "DATA_GOV_IN_API_KEY": "from-env",
        },
        secrets={"DATA_GOV_IN_API_KEY": "from-secrets"},
    )
    assert settings.data_gov_in_api_key == "from-secrets"
    assert settings.selected_provider() == "data.gov.in"
