# KrishiMitra — Farm Decisions MVP

A standalone, hackathon-ready Streamlit prototype for a farmer decision journey: describe a farm, compare crop fit and gross margins, inspect provider-sourced mandi prices when configured, and compare selling now with a storage scenario.

## Important: demo data only

The crop catalog, yields, costs, storage facilities, machinery listings and finance examples are illustrative. Mandi observations come only from the Dharun India API, which attributes its daily data to AGMARKNET through data.gov.in; if the API has no matching records or is unavailable, the app says so and never substitutes the sample CSV. There are no verified forecasts, real scheme/eligibility listings, bookings or payments. Scheme rows are placeholders, not real programs. Crop-health guidance is conservative and non-diagnostic. Do not use this demo as agronomic, financial, medical, or government-benefit advice.

## Features

- Madhya Pradesh Farm Plan catalogs for 55 districts and 11 agro-climatic zones, with partial and pending mappings explicitly labeled; the crop list includes Soybean, Wheat, Gram, Garlic, Cotton, and Red Chilli.
- Separate soil-group and soil-texture inputs, optional measured soil fields, irrigation type, seasonal irrigation-water estimate, and clearly user-entered weather scenarios.
- Explainable weighted crop-fit rules with hard season mismatch handling and transparent missing-data output; a score is withheld until required crop and location inputs are verified.
- Nutrient planning and crop calendar views that display verification status; crop rates and dates without current sources stay pending, while historical Cotton/Red Chilli context is marked outdated.
- Multiple farm profiles are saved persistently in the local SQLite database at `data/farm_profiles.sqlite3` and reloadable across app sessions. No authentication or cloud sync is configured.
- Gross-margin simulator with visible assumptions and editable price/yield scenario.
- Farm area entry in hectares, acres, Bigha or Biswa; Bigha/Biswa require a verified district- and village-specific conversion and source.
- Standard crop yield assumptions in metric tonnes per hectare, with kilogram, quintal and metric-tonne display options and ₹/quintal pricing.
- Fertilizer-rate conversions among kg/acre, kg/hectare and gram/acre; water-volume conversion between litres and cubic metres; irrigation-volume estimates from area and depth; and metre/kilometre conversion.
- Consistent INR display with Indian digit grouping (for example, ₹1,00,000), DD/MM/YYYY date display, and a small Hindi agricultural terminology glossary.
- A session-only Madhya Pradesh district/crop/mandi configuration template. It starts empty: district, crop suitability and mandi records are not verified or supplied as official data.
- Optional Dharun mandi observations for Madhya Pradesh districts Indore, Ujjain, Dewas, Khargone and Khandwa and commodities reported by Dharun; exact commodity and market names are accepted only from API responses. Prices are normalized to ₹/quintal.
- A separately opt-in illustrative mandi-history chart; it is never blended with provider observations or projected into a forecast.
- Verified MSP references for Soybean, Wheat and Gram with official PIB source links and marketing seasons; no garlic MSP is inferred.
- Sell-now vs. store comparison with kilogram, quintal or metric-tonne quantity entry, ₹/quintal prices, storage costs and estimated loss.
- Searchable illustrative warehouse directory; no availability verification or booking.
- Conservative crop-symptom observation guidance with an expert-referral safety notice.
- Scheme/insurance placeholders with no fabricated program eligibility.
- Demo machinery directory and request preview that makes no reservation.
- Session-only farm finance ledger with sample and user-entered demo transactions.

## Run on Windows / VS Code

1. Install Python 3.10 or newer and open this folder in VS Code.
2. In the VS Code terminal, create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks activation, use `.\.venv\Scripts\python.exe` instead of activating.
3. Install dependencies and launch:

   ```powershell
   python -m pip install -r requirements.txt
   python -m streamlit run app.py
   ```

4. Open the local URL printed by Streamlit (normally `http://localhost:8501`).

## Dharun mandi API and official MSP

The sole external mandi-price provider is the [Dharun India API](https://api.dharun.dev/docs/mandi). It returns daily wholesale mandi records attributed to AGMARKNET through data.gov.in. The app uses `GET https://api.dharun.dev/v1/mandi` and `GET https://api.dharun.dev/v1/mandi/commodities`; filters are sent as query parameters. API keys are optional for ordinary requests.

Set `DHARUN_API_KEY` in the process environment or Streamlit secrets only if you have an optional key for higher rate limits. Requests use the Bearer authorization header; the key is never hard-coded or shown in errors. The [.env.example](.env.example) file is a template, not automatically loaded as a dotenv file. Other settings are `DHARUN_TIMEOUT_SECONDS` (default 20), `MARKET_CACHE_TTL` (default 3600 seconds), `MARKET_STALE_THRESHOLD_HOURS` (default 48), and `MARKET_MAX_RETRIES` (default 2, maximum 5).

`data/market/config.json` scopes the app to Bhopal, Dewas, Indore, Khandwa, Khargone, and Ujjain, plus the configured Dharun-reported commodity labels. Dharun’s live commodity list is checked before price requests; the app does not assume these crops exist in each district or hard-code market availability. Bhopal and Khargone include named market queries to improve coverage. The configured catalog contains 106 provider commodity labels. Gram maps Dharun’s Bengal Gram(Gram)(Whole) label to Gram. Green Chilli and Red Chilli remain separate provider commodities. A listed crop does not guarantee a price record in every district each day. The **Latest refresh diagnostics** table reports which districts returned valid records on that sync, separately from older rows already stored. The separate **Discover all commodities reported by Dharun** action displays the provider's full MP list and reported market counts without adding discoveries to the farmer-facing crop configuration.

The **Refresh Prices Now** button performs a real API sync. Successful validated observations are stored in `data/market/mandi_prices.csv` and `data/market/sync_metadata.json`; records append/update by state, district, market, commodity, variety, grade and arrival date. The repository includes a fetched Dec 2–31, 2026 price-history snapshot; sync metadata remains runtime-only. Empty results do not replace history, and a failed request retains the last valid rows while recording the failed attempt. Each refresh exposes API connection result, the returned commodity list, configured commodity/district counts, received/valid/rejected/stored record counts, the exact no-data reason, and per-commodity API-name/latest-day checks. Availability is reported separately from freshness as `API_CONNECTED_DATA_AVAILABLE`, `API_CONNECTED_NO_MATCHING_DATA`, `API_UNREACHABLE`, `API_ERROR`, or `STORED_DATA_STALE`; a reachable API with no matching crop records is not called unavailable. The app displays API fetch time separately from arrival/report date and last successful sync. Freshness is based on the actual arrival/report date: `RECENT`, `STALE`, or `UNAVAILABLE`; `DEMO` appears only inside the explicitly enabled illustrative-history section. Dharun supports a rolling 30-day date lookup; the full-commodity sync uses latest-day requests to avoid thousands of historical calls, while previously stored rows remain in the local CSV.

To build historical price context, run the sync command on a persistent host every day (the CSV is the dated observation store; this command does not fabricate missing prices). When a configured district or named market has no stored records, the sync looks back up to 29 days for that district or market and stores its latest valid dated response. It does not substitute another district's or market's prices. To synchronize independently of Streamlit, run:

```powershell
py -m scripts.sync_market_prices
```

Schedule that command with an external scheduler. For a Linux cron host, the equivalent Asia/Kolkata entries are `0 10 * * *` and `0 15 * * *`; the corresponding UTC entries are `30 4 * * *` and `30 9 * * *`. Dharun checks its upstream dataset about every three hours, so more frequent local syncs cannot make upstream prices newer.

The app and simulator use INR per quintal. Dharun’s response fields observed for price records are `state`, `district`, `market`, `commodity`, `variety`, `grade`, `date`, `min_price`, `max_price`, and `modal_price`; source metadata is retained for audit. Invalid records are rejected, and duplicates preserve distinct varieties and grades. Historical requests use the documented `date` filter only within the rolling 30-day window.

MSP remains separate from mandi observations and continues to come from verified government notifications in `data/market/msp.csv`. An announced MSP is not an actual mandi price and does not guarantee procurement. Price comparisons require an explicitly selected verified crop season and marketing year; no comparison is inferred when a matching record is unavailable. Garlic has no configured MSP.

The verified MSP references in `data/market/msp.csv` are:

- Soybean ₹5,708/quintal, Kharif 2026–27, PIB notification 13/05/2026.
- Wheat ₹2,610/quintal and Gram ₹5,958/quintal, Rabi 2027–28, PIB notification 30/09/2026. These supplied values are for 2027–28, not Rabi 2026–27.

The source links and verification dates are stored with each row. Garlic has no MSP row in this reference file; the app does not infer one. The sample mandi CSV remains synthetic and is shown only after the user enables its separate demo-history control.

## Run tests

Install the test extra with `py -m pip install -r requirements-dev.txt`, then run:

```powershell
py -m pytest
```

## Docker

From this folder:

```powershell
docker build -t krishimitra-mvp .
docker run --rm -p 8501:8501 krishimitra-mvp
```

Then open `http://localhost:8501`.

## Five-minute demo narrative

1. **Set up a farm:** keep the seeded 2-hectare Loamy/Rabi profile or change soil, season and water; discuss why rule-based candidates rank differently.
2. **Compare crop economics:** select Wheat or Chickpea and adjust price/yield; explain that gross margin is a transparent scenario, not a promised return.
3. **Explore mandi context:** inspect Dharun-reported data when available, or enable the separate fabricated demo history and call out that it is not live market data.
4. **Make a storage decision:** enter a possible future price, holding cost and quality loss; compare net scenario values before real-world logistics and risk.
5. **Show supporting tools:** filter sample facilities/machinery, try symptom observation guidance, inspect scheme placeholders, then add a transaction to the session-only finance ledger.

## Data provenance and limitations

Files under `data/sample/` were authored solely to make the demonstration interactive; they are not sourced from a market, government agency, provider or farmer record. The sample mandi CSV is synthetic. Dates, catalog prices, soil/weather ranges, NPK references, input costs, crop windows and crop profiles are synthetic. The crop catalog contains rough sample assumptions and no location-specific calibration. Provider observations are kept separately from demo history, with source and retrieval time displayed. No fabricated future price forecast is produced.

Crop catalog yields use metric tonnes per hectare; crop scenario prices and normalized mandi observations use Indian rupees per quintal. Provider prices reported per metric tonne are divided by 10 before use. Weight conversion uses 100 kilograms per quintal and 1,000 kilograms per metric tonne. Hectares and acres use a fixed standard conversion. Bigha and Biswa sizes are not assumed: users must provide and confirm a source-backed hectares-per-unit factor for the entered district and village before those values are converted.

Fertilizer-rate conversions use kg/hectare as the calculation basis, with the standard acre/hectare relationship. Irrigation volume uses 1 mm over 1 hectare = 10 cubic metres; this computes volume only and is not an agronomic recommendation. Numeric values remain numeric in calculation and source data; Indian grouping and DD/MM/YYYY are display formats. The district configuration remains unverified, and the Hindi glossary does not translate the full interface.

Crop suitability uses explicit catalog soil, season, pH, moisture, water and optional user-entered weather ranges; the scores are transparent demo fit checks, not a predictive model. District soil profiles are supplied by the user, saved for the current session, and displayed as unverified. No official MP soil dataset, seasonal calendar, live weather feed, verified NPK prescription, or local seed/fertilizer/pesticide price source is included. `data/sample/agronomy_profiles.csv` is synthetic starter content; its rates and prices must be checked against a Soil Health Card, approved labels, local agronomists and current supplier quotes before any real-world use. Input-cost components are shown within the crop catalog's existing all-in cost, not added a second time.

## Project layout

```text
app.py
krishimitra/modules/   # independently testable domain logic and market services
krishimitra/ui/         # shared top bar, page headers, context, and translations
app_pages/              # Streamlit navigation pages
data/market/            # provider scope, verified MSP references, ignored runtime cache
data/sample/            # synthetic, clearly identified demo CSVs
tests/                  # focused pytest suites
```

## Application interface

The app uses a Streamlit sidebar navigation shell grouped into Farm Intelligence,
Market Intelligence, Selling Decisions, Resources, and Farm Management. A shared
top bar shows the current page, saved district context, active theme, and
English/Hindi selector. Light and dark appearances are configured in
`.streamlit/config.toml`; Streamlit Settings persists the browser appearance
choice.

The Overview page is action-first and shows only available market or session
state. The module pages preserve their existing backend logic while labeling
observations, sample content, placeholders, and unverified sources clearly.
