import unittest

from krishimitra.modules.agronomy import save_farm_soil_profile
from krishimitra.modules.district_service import find_mp_district, load_mp_district_catalog


class AgronomyCatalogTests(unittest.TestCase):
    def test_mp_district_catalog_has_unique_ids_and_known_zone_references(self):
        catalogs = load_mp_district_catalog()
        districts = catalogs["district_catalog"]["districts"]
        self.assertEqual(len(districts), 55)
        self.assertEqual(len({item["district_id"] for item in districts}), 55)
        self.assertIsNone(find_mp_district("Harda", catalogs)["agro_climatic_zone_id"])
        self.assertEqual(find_mp_district("Hoshangabad", catalogs)["district_name"], "Narmadapuram")

    def test_farm_soil_profile_keeps_group_and_texture_distinct(self):
        saved = save_farm_soil_profile(
            {},
            profile_id="farm-1",
            district="Indore",
            village="Example village",
            soil_group="Medium Black Soil",
            soil_texture="Clay Loam",
            soil_ph=7.1,
            soil_moisture_pct=22,
            data_source="Laboratory Test",
            measurement_notes="Example test record",
        )
        self.assertEqual(saved["farm-1"]["soil_group"], "Medium Black Soil")
        self.assertEqual(saved["farm-1"]["soil_texture"], "Clay Loam")
        self.assertEqual(saved["farm-1"]["soil_ph"], 7.1)

    def test_farm_soil_profile_rejects_invalid_fields(self):
        with self.assertRaisesRegex(ValueError, "soil group"):
            save_farm_soil_profile(
                {}, profile_id="farm-1", district="Indore", soil_group="Loamy",
                soil_texture="Sandy", data_source="Unknown",
            )
        with self.assertRaisesRegex(ValueError, "between 0 and 14"):
            save_farm_soil_profile(
                {}, profile_id="farm-1", district="Indore", soil_group="Other / Unknown",
                soil_texture="Other / Unknown", soil_ph=15, data_source="Unknown",
            )


if __name__ == "__main__":
    unittest.main()
