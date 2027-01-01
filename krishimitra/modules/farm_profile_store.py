from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "farm_profiles.sqlite3"


class FarmProfileStore:
    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS farms (
                    profile_id TEXT PRIMARY KEY,
                    farmer_id TEXT,
                    name TEXT,
                    district TEXT NOT NULL,
                    district_id TEXT,
                    block TEXT,
                    village TEXT,
                    latitude REAL,
                    longitude REAL,
                    agro_climatic_zone_id TEXT,
                    area_hectares REAL NOT NULL,
                    area_value REAL,
                    land_unit TEXT,
                    hectares_per_local_unit REAL,
                    area_conversion_source TEXT,
                    area_conversion_verified INTEGER NOT NULL DEFAULT 0,
                    soil_group TEXT,
                    soil_texture TEXT,
                    soil_depth_cm REAL,
                    soil_ph REAL,
                    soil_moisture_pct REAL,
                    organic_carbon_pct REAL,
                    nitrogen_status TEXT,
                    phosphorus_status TEXT,
                    potassium_status TEXT,
                    sulphur_status TEXT,
                    zinc_status TEXT,
                    iron_status TEXT,
                    copper_status TEXT,
                    manganese_status TEXT,
                    boron_status TEXT,
                    electrical_conductivity_ds_m REAL,
                    sand_pct REAL,
                    silt_pct REAL,
                    clay_pct REAL,
                    water_holding_capacity_pct REAL,
                    soil_test_date TEXT,
                    data_source TEXT,
                    measurement_notes TEXT,
                    soil_health_card_filename TEXT,
                    available_irrigation_water_mm REAL,
                    irrigation_type TEXT,
                    season TEXT,
                    weather_rainfall_mm REAL,
                    weather_temperature_c REAL,
                    provenance TEXT,
                    extra_json TEXT,
                    created_at TEXT,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS farm_plots (
                    plot_id TEXT PRIMARY KEY,
                    farm_profile_id TEXT NOT NULL,
                    name TEXT,
                    village TEXT,
                    area_hectares REAL,
                    soil_group TEXT,
                    soil_texture TEXT,
                    created_at TEXT,
                    updated_at TEXT,
                    FOREIGN KEY(farm_profile_id) REFERENCES farms(profile_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS soil_test_history (
                    test_id TEXT PRIMARY KEY,
                    farm_profile_id TEXT NOT NULL,
                    test_date TEXT,
                    data_source TEXT,
                    values_json TEXT,
                    filename TEXT,
                    notes TEXT,
                    created_at TEXT,
                    FOREIGN KEY(farm_profile_id) REFERENCES farms(profile_id) ON DELETE CASCADE
                );
                """
            )

    def list_profiles(self) -> dict[str, dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM farms ORDER BY updated_at DESC"
            ).fetchall()
        profiles: dict[str, dict[str, Any]] = {}
        for row in rows:
            profile = dict(row)
            profile["area_conversion_verified"] = bool(profile["area_conversion_verified"])
            for key in (
                "extra_json",
            ):
                if profile.get(key):
                    try:
                        profile.update(json.loads(profile[key]))
                    except json.JSONDecodeError:
                        pass
                profile.pop(key, None)
            profile["profile_id"] = profile["profile_id"]
            profiles[profile["profile_id"]] = profile
        return profiles

    def upsert_profile(self, profile: dict[str, Any]) -> str:
        profile_id = str(profile["profile_id"])
        fields = (
            "profile_id", "farmer_id", "name", "district", "district_id", "block",
            "village", "latitude", "longitude", "agro_climatic_zone_id",
            "area_hectares", "area_value", "land_unit", "hectares_per_local_unit",
            "area_conversion_source", "area_conversion_verified", "soil_group",
            "soil_texture", "soil_depth_cm", "soil_ph", "soil_moisture_pct",
            "organic_carbon_pct", "nitrogen_status", "phosphorus_status",
            "potassium_status", "sulphur_status", "zinc_status", "iron_status",
            "copper_status", "manganese_status", "boron_status",
            "electrical_conductivity_ds_m", "sand_pct", "silt_pct", "clay_pct",
            "water_holding_capacity_pct", "soil_test_date", "data_source",
            "measurement_notes", "soil_health_card_filename",
            "available_irrigation_water_mm", "irrigation_type", "season",
            "weather_rainfall_mm", "weather_temperature_c", "provenance",
            "created_at", "updated_at",
        )
        columns = ", ".join(fields)
        placeholders = ", ".join("?" for _ in fields)
        updates = ", ".join(f"{field}=excluded.{field}" for field in fields if field != "profile_id")
        values = []
        for field in fields:
            value = profile.get(field)
            if field == "area_conversion_verified":
                value = int(bool(value))
            values.append(value)
        with self._connect() as connection:
            connection.execute(
                f"INSERT INTO farms ({columns}) VALUES ({placeholders}) "
                f"ON CONFLICT(profile_id) DO UPDATE SET {updates}",
                values,
            )
        return profile_id

    def delete_profile(self, profile_id: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM farms WHERE profile_id=?", (profile_id,))
