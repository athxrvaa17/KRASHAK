# KrishiMitra — Farm Decisions MVP

A standalone, hackathon-ready Streamlit prototype for a farmer decision journey: describe a farm, compare crop fit and gross margins, inspect provider-sourced mandi prices when configured, and compare selling now with a storage scenario.

## Important: demo data only

The crop catalog, yields, costs, storage facilities, machinery listings and finance examples are illustrative. Official mandi observations can be loaded from Data.gov.in / AGMARKNET or CEDA when credentials are configured; without credentials, the app reports market data as unavailable and does not silently substitute the sample CSV. There are no verified forecasts, real scheme/eligibility listings, bookings or payments. Scheme rows are placeholders, not real programs. Crop-health guidance is conservative and non-diagnostic. Do not use this demo as agronomic, financial, medical, or government-benefit advice.

## Features

- Farm profile and transparent rule-based crop-fit ranking (soil, season, water assumption).
- Optional user-entered district soil profiles (soil type, pH and moisture) and local weather-scenario inputs, with water availability adjusted by entered forecast rain; no district soil database or live weather feed is supplied.
- Rule-based NPK planning quantities, a Kharif/Rabi/Zaid calendar, and seed/fertilizer/pesticide cost breakdowns using synthetic catalog assumptions that are prominently marked unverified.
- Gross-margin simulator with visible assumptions and editable price/yield scenario.
- Farm area entry in hectares, acres, Bigha or Biswa; Bigha/Biswa require a verified district- and village-specific conversion and source.
- Standard crop yield assumptions in metric tonnes per hectare, with kilogram, quintal and metric-tonne display options and ₹/quintal pricing.
- Fertilizer-rate conversions among kg/acre, kg/hectare and gram/acre; water-volume conversion between litres and cubic metres; irrigation-volume estimates from area and depth; and metre/kilometre conversion.
- Consistent INR display with Indian digit grouping (for example, ₹1,00,000), DD/MM/YYYY date display, and a small Hindi agricultural terminology glossary.
- A session-only Madhya Pradesh district/crop/mandi configuration template. It starts empty: district, crop suitability and mandi records are not verified or supplied as official data.
- Optional official-provider mandi observations for Madhya Pradesh districts Indore, Ujjain and Dewas and Soybean, Wheat, Gram and Garlic; market names are taken from provider responses, not hard-coded. Each price carries source/date context and is normalized to ₹/quintal.
- A separately opt-in illustrative mandi-history chart and recent-mean baseline (not an AI prediction); it is never blended with provider observations.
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

## Official MSP and mandi data

The app defaults to `MARKET_DATA_PROVIDER=auto`: Data.gov.in is selected when its key is configured, otherwise CEDA is selected when its key is configured. Set credentials as environment variables or Streamlit secrets. See [.env.example](.env.example); it is a template, not automatically loaded as a dotenv file. Never commit a real key. The app does not embed or use the public sample Data.gov.in key.

| Setting | Purpose |
| --- | --- |
| `DATA_GOV_IN_API_KEY` | Personal key from the Data.gov.in account page. The adapter calls the documented AGMARKNET resource with `api-key`, `format=json`, `offset`, `limit` (at most 1000), and state/district/commodity filters. |
| `CEDA_API_KEY` | CEDA bearer token. The adapter uses the documented commodity and geography lookups, then resolves provider market IDs/names before requesting prices. |
| `CEDA_PRICE_UNIT` | Required for CEDA because its documented price response schema omits a unit. Set only after verifying the unit for your CEDA account/data; supported values include `INR/quintal` and `INR/tonne`. Tonne prices are divided by 10 before use. |
| `MARKET_DATA_PROVIDER` | `auto`, `data.gov.in`, `ceda`, or `offline`. |
| `MARKET_CACHE_TTL_SECONDS` | Cache duration (default 900 seconds). |
| `MARKET_STALE_THRESHOLD_HOURS` | Age after which cached observations are explicitly marked stale (default 24 hours). |
| `MARKET_MAX_RETRIES` | Bounded retries for transient provider failures (default 2; maximum 5). |

The provider query scope is configured in `data/market/config.json`. It identifies the requested state, districts, crop aliases and provider commodity terms; it contains no assumed mandi names. The app attempts a refresh on startup when the cache has expired and also provides a manual sidebar refresh. A failed refresh leaves the last successful `data/market/latest.json` cache intact and displays the error and stale status. See the [Data.gov.in AGMARKNET resource API](https://www.data.gov.in/backend/dataapi/v1/swagger/9ef84268-d588-465a-a308-a864a43d0070) and [CEDA API documentation](https://api.ceda.ashoka.edu.in/documentation/). Data.gov.in's API documentation does not define an arrivals quantity/unit in its response schema, so arrivals are not displayed. CEDA's date range is the latest 30 days. Both adapters use provider-returned prices only; no live API was called in this implementation because no provider credentials were configured. Provider request shapes are tested with mocked responses.

Mandi observations and the simulator's market-price option use INR per quintal. The Data.gov.in AGMARKNET adapter treats the resource's reported market prices as rupees per quintal. CEDA unit metadata is not present in its documented price response and must be explicitly configured; unknown units are rejected. Records with invalid values, unsupported units, or out-of-scope districts/crops are skipped and counted. Duplicate market/day/commodity/variety/grade rows are removed. Arrival quantities are retained only when a provider explicitly supplies a quantity unit.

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
3. **Explore mandi context:** choose Wheat or Tomato, show the fabricated history and the recent-mean baseline, and call out that it is not live or validated.
4. **Make a storage decision:** enter a possible future price, holding cost and quality loss; compare net scenario values before real-world logistics and risk.
5. **Show supporting tools:** filter sample facilities/machinery, try symptom observation guidance, inspect scheme placeholders, then add a transaction to the session-only finance ledger.

## Data provenance and limitations

Files under `data/sample/` were authored solely to make the demonstration interactive; they are not sourced from a market, government agency, provider or farmer record. The sample mandi CSV is synthetic. Dates, catalog prices, soil/weather ranges, NPK references, input costs, crop windows and crop profiles are synthetic. The crop catalog contains rough sample assumptions and no location-specific calibration. The demo baseline repeats an average and has no predictive validation. Provider observations are kept separately from demo history, with source and retrieval time displayed.

Crop catalog yields use metric tonnes per hectare; crop scenario prices and normalized mandi observations use Indian rupees per quintal. Provider prices reported per metric tonne are divided by 10 before use. Weight conversion uses 100 kilograms per quintal and 1,000 kilograms per metric tonne. Hectares and acres use a fixed standard conversion. Bigha and Biswa sizes are not assumed: users must provide and confirm a source-backed hectares-per-unit factor for the entered district and village before those values are converted.

Fertilizer-rate conversions use kg/hectare as the calculation basis, with the standard acre/hectare relationship. Irrigation volume uses 1 mm over 1 hectare = 10 cubic metres; this computes volume only and is not an agronomic recommendation. Numeric values remain numeric in calculation and source data; Indian grouping and DD/MM/YYYY are display formats. The district configuration form is session-only and unverified, and the Hindi glossary does not translate the full interface.

Crop suitability uses explicit catalog soil, season, pH, moisture, water and optional user-entered weather ranges; the scores are transparent demo fit checks, not a predictive model. District soil profiles are supplied by the user, saved for the current session, and displayed as unverified. No official MP soil dataset, seasonal calendar, live weather feed, verified NPK prescription, or local seed/fertilizer/pesticide price source is included. `data/sample/agronomy_profiles.csv` is synthetic starter content; its rates and prices must be checked against a Soil Health Card, approved labels, local agronomists and current supplier quotes before any real-world use. Input-cost components are shown within the crop catalog's existing all-in cost, not added a second time.

## Project layout

```text
app.py
krishimitra/modules/   # independently testable domain logic and market services
data/market/            # provider scope, verified MSP references, ignored runtime cache
data/sample/            # synthetic, clearly identified demo CSVs
tests/                  # focused pytest suites
```
