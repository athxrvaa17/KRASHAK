from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from krishimitra.modules.market_normalizer import canonical_crop


DEFAULT_MSP_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "market" / "msp.csv"
)


def load_msp_records(path: Path = DEFAULT_MSP_PATH) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8", newline="") as file:
        records = list(csv.DictReader(file))
    verified = []
    for record in records:
        if record.get("verification_status") != "verified":
            continue
        amount = float(record["value_inr_per_quintal"])
        if amount <= 0 or not record.get("source_url") or not record.get("notification_date"):
            raise ValueError("Verified MSP rows require a positive value and official provenance.")
        verified.append(
            {
                **record,
                "crop": canonical_crop(record.get("crop")) or record["crop"],
                "value_inr_per_quintal": amount,
            }
        )
    return verified


def get_msp_reference(
    crop: str,
    records: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    canonical = canonical_crop(crop)
    if canonical is None:
        return None
    for record in records if records is not None else load_msp_records():
        if canonical_crop(record.get("crop")) == canonical:
            return record
        aliases = str(record.get("aliases", "")).split("|")
        if any(canonical_crop(alias) == canonical for alias in aliases):
            return record
    return None
