# Farm Plan data status

## Implementation assessment

KRASHAK remains a single-entrypoint Streamlit application. `app.py` hosts the existing tabs, reusable business logic is under `krishimitra/modules/`, sample CSV data lives under `data/sample/`, and no application database is configured. Farm profiles therefore remain session-scoped.

The Farm Plan now reads separate district/zone, crop, weight, and calendar catalogs from `data/agronomy/`. The former sample crop catalog is still used by the separate Economics and regional-reference features.

## Current verification boundary

- The district directory has 55 entries. Zone mappings are marked `PARTIALLY_VERIFIED` when based on published regional groupings; newly split districts and ambiguous cases remain `DATA_PENDING`.
- Six crop records are present: Soybean, Wheat, Gram/Chana, Garlic, Cotton, and Red Chilli. The first four retain their product-spec season scope as `DATA_PENDING`. Cotton and Red Chilli have historical source-backed Kharif context, but are labeled `OUTDATED` and are not eligible for suitability scoring.
- Soil compatibility, district/zone compatibility, water requirements, irrigation suitability, crop pH/weather ranges, sowing/harvest windows, and fertilizer rates remain null where a verified source has not been loaded.
- Recommendation weights are stored separately and labeled illustrative, not scientifically validated.
- Consequently the UI may show `Insufficient data`; it does not manufacture a suitability score, water requirement, NPK rate, crop variety, or calendar date.
- NPK calculations require both crop and nutrient recommendation records to be `VERIFIED`. Nutrient amounts are kept distinct from commercial fertilizer-product amounts.
- Weather values are farmer-entered scenarios only. Rainfall is not added to irrigation-water availability.

## Sources recorded

- Government of Madhya Pradesh district directory: <https://cmhelpline.mp.gov.in/District_psm_lists.aspx>
- ICAR-Central Agroforestry Research Institute, *Agro-climatic Zones of Madhya Pradesh* (2026): <https://cafri.res.in/wp-content/uploads/2026/01/Madhya-Pradesh.pdf>
- ICAR-CRIDA, *District Agriculture Profile and Contingency Plan: Dewas* (2012): <https://www.icar-crida.res.in/CP/madhya%20pradesh/MP5-Dewas-26.6.12.pdf>
- ICAR-CRIDA, *National Agromet Advisory Service Bulletin (Madhya Pradesh)* (8 August 2022): <https://www.icar-crida.res.in/wdu/archives/NAAS-08-August-2022_revised.pdf>

These support the maintained administrative and regional catalogs, with the partial/pending qualifications recorded in the JSON data. They do not establish current crop-level recommendations for every district.

## References reviewed but not used as current verified Farm Plan values

- ICAR-CRIDA, *Enhancing Rabi Production Plan* (2016), includes historical regional wheat/chickpea guidance: <https://www.icar-crida.res.in/assets/img/Technicalblletins/ERP%20Plan_2016%20Final_23%20Complete%20%20Book.pdf>
- ICAR, *Rabi Agro-Advisory for Farmers 2021–22*, includes garlic guidance but is not an MP district-specific current recommendation: <https://www.icar.gov.in/sites/default/files/2022-09/Rabi-Agro-Advisory-2021-22_0.pdf>
- ICAR-CRIDA, *Crop and Contingency Planning for Rainfed Regions of India* (2008–09), contains a Malwa soybean-based system but is historical and domain-limited: <https://www.icar-crida.res.in/assets/img/Books/2008-09/Contingency.pdf>
- Cotton’s listed second-fortnight-of-June sowing window is historical Dewas guidance from 2012. Red Chilli’s Kharif context comes from an August 2022 advisory that mentioned nursery preparation, not an exact sowing date. Both source records are `OUTDATED`; neither supplies current MP-wide recommendation rates or suitability limits.

No value from those references has been promoted to `VERIFIED` in the crop catalog. A domain review should confirm source recency, district/zone applicability, units, and recommendation context before those values are entered.

## Persistence and next steps

Farm Plan profiles support permanent local save/update/delete/reload through
`data/farm_profiles.sqlite3`. The database stores farm and plot context, soil
measurements, source metadata, test-report filenames, and profile timestamps.
It has no authentication or cloud sync. Next data work should attach current
university/department sources for the four crops, then populate validated
district-specific crop suitability and calendar records, and only then enable
score and NPK outputs for those combinations.
