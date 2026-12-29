# KrishiMitra — Farm Decisions MVP

A standalone, hackathon-ready Streamlit prototype for an illustrative farmer decision journey: describe a farm, compare crop fit and gross margins, inspect sample mandi prices, and compare selling now with a storage scenario.

## Important: demo data only

This app is an offline prototype. **Every price, yield, cost, storage facility, machinery listing and transaction is illustrative sample data.** There are no live market feeds, verified forecasts, real scheme/eligibility listings, bookings, payments, or external integrations. Scheme rows are placeholders, not real programs. Crop-health guidance is conservative and non-diagnostic. Do not use this demo as agronomic, financial, medical, or government-benefit advice.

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
- Sample mandi-price history and a deliberately simple recent-mean baseline (not an AI prediction).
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

## Run tests

The focused core-logic tests use the Python standard library:

```powershell
python -m unittest discover -s tests -v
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

Files under `data/sample/` were authored solely to make the demonstration interactive; they are not sourced from a market, government agency, provider or farmer record. Dates, prices, soil/weather ranges, NPK references, input costs, crop windows and crop profiles are synthetic. The crop catalog contains rough sample assumptions and no location-specific calibration. The forecast repeats an average and has no predictive validation. Replace these files only with appropriately licensed, verified, current sources and expose provenance/update time before any real-world use.

Crop catalog yields use metric tonnes per hectare; crop farmgate prices and mandi observations use Indian rupees per quintal. Weight conversion uses 100 kilograms per quintal and 1,000 kilograms per metric tonne. Hectares and acres use a fixed standard conversion. Bigha and Biswa sizes are not assumed: users must provide and confirm a source-backed hectares-per-unit factor for the entered district and village before those values are converted.

Fertilizer-rate conversions use kg/hectare as the calculation basis, with the standard acre/hectare relationship. Irrigation volume uses 1 mm over 1 hectare = 10 cubic metres; this computes volume only and is not an agronomic recommendation. Numeric values remain numeric in calculation and source data; Indian grouping and DD/MM/YYYY are display formats. The district configuration form is session-only and unverified, and the Hindi glossary does not translate the full interface.

Crop suitability uses explicit catalog soil, season, pH, moisture, water and optional user-entered weather ranges; the scores are transparent demo fit checks, not a predictive model. District soil profiles are supplied by the user, saved for the current session, and displayed as unverified. No official MP soil dataset, seasonal calendar, live weather feed, verified NPK prescription, or local seed/fertilizer/pesticide price source is included. `data/sample/agronomy_profiles.csv` is synthetic starter content; its rates and prices must be checked against a Soil Health Card, approved labels, local agronomists and current supplier quotes before any real-world use. Input-cost components are shown within the crop catalog's existing all-in cost, not added a second time.

## Project layout

```text
app.py
krishimitra/modules/   # independently testable domain logic
data/sample/           # synthetic, clearly identified demo CSVs
tests/                 # focused standard-library unit tests
```
