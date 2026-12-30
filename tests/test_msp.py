from pathlib import Path

from krishimitra.modules.msp import get_msp_reference, load_msp_records


def test_only_verified_official_msp_references_are_available():
    records = load_msp_records()
    assert {row["crop"] for row in records} == {"Soybean", "Wheat", "Gram"}

    soybean = get_msp_reference("Soyabean", records)
    wheat = get_msp_reference("Gehu", records)
    gram = get_msp_reference("Chana", records)
    assert soybean["value_inr_per_quintal"] == 5708
    assert soybean["marketing_year"] == "2026-27"
    assert soybean["season"] == "Kharif"
    assert soybean["notification_date"] == "2026-05-13"
    assert wheat["value_inr_per_quintal"] == 2610
    assert wheat["marketing_year"] == "2027-28"
    assert gram["value_inr_per_quintal"] == 5958
    assert gram["marketing_year"] == "2027-28"
    assert get_msp_reference("Garlic", records) is None
    assert all(row["verification_status"] == "verified" for row in records)
    assert all(row["source_url"].startswith("https://pib.gov.in/") for row in records)


def test_unverified_rows_are_not_returned(tmp_path: Path):
    msp_path = tmp_path / "msp.csv"
    msp_path.write_text(
        "crop,value_inr_per_quintal,source_url,notification_date,verification_status\n"
        "Soybean,5708,https://example.gov,2026-05-13,pending\n",
        encoding="utf-8",
    )
    assert load_msp_records(msp_path) == []
