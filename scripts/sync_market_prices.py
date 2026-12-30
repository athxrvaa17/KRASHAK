from __future__ import annotations

import json
import sys

from krishimitra.modules.market_service import MarketSettings, refresh_market_prices


def main() -> int:
    settings = MarketSettings.from_sources()
    result = refresh_market_prices(settings)
    summary = {
        "status": result["status"],
        "api_connection_result": result["api_connection_result"],
        "diagnostics": result["diagnostics"],
        "no_data_reason": result["no_data_reason"],
        "source": result["source"],
        "last_successful_sync_at": result["last_successful_sync_at"],
        "latest_observation_date": result["latest_observation_date"],
        "sync_result": result.get("sync_result"),
        "error": result.get("error"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if result.get("error") else 0


if __name__ == "__main__":
    sys.exit(main())
