# KrishiMitra — Farm Decisions MVP

A standalone, hackathon-ready Streamlit prototype for an illustrative farmer decision journey: describe a farm, compare crop fit and gross margins, inspect sample mandi prices, and compare selling now with a storage scenario.

## Important: demo data only

This app is an offline prototype. **Every price, yield, cost, storage facility, machinery listing and transaction is illustrative sample data.** There are no live market feeds, verified forecasts, real scheme/eligibility listings, bookings, payments, or external integrations. Scheme rows are placeholders, not real programs. Crop-health guidance is conservative and non-diagnostic. Do not use this demo as agronomic, financial, medical, or government-benefit advice.

## Features

- Farm profile and transparent rule-based crop-fit ranking (soil, season, water assumption).
- Gross-margin simulator with visible assumptions and editable price/yield scenario.
- Sample mandi-price history and a deliberately simple recent-mean baseline (not an AI prediction).
- Sell-now vs. store comparison with user-controlled future price, storage costs and estimated loss.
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

Files under `data/sample/` were authored solely to make the demonstration interactive; they are not sourced from a market, government agency, provider or farmer record. Dates and prices are synthetic. The crop catalog contains rough sample assumptions and no location-specific calibration. The forecast repeats an average and has no predictive validation. Replace these files only with appropriately licensed, verified, current sources and expose provenance/update time before any real-world use.

## Project layout

```text
app.py
krishimitra/modules/   # independently testable domain logic
data/sample/           # synthetic, clearly identified demo CSVs
tests/                 # focused standard-library unit tests
```
