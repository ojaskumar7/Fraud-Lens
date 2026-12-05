# FraudLens

FraudLens is a local investigation tool for simulated PaySim transactions. XGBoost and deterministic rules rank candidates for review. A three-agent LangGraph workflow gathers transaction evidence, analyzes connected accounts with NetworkX, and produces a cited report. Streamlit calls FastAPI for the queue and reports.

## Run the local demo

Use Python 3.12 or newer and `uv`. Run these commands from the repository root.

1. If `data/paysim.sqlite3` already contains scores, continue to step 2. To prepare a fresh snapshot, put the extracted PaySim CSV at `data/paysim.csv` and run:

   ```sh
   python3 -m fraudlens.data.paysim data/paysim.csv data/paysim.sqlite3
   uv run python -m fraudlens.detection.training data/paysim.sqlite3
   ```

   For an existing imported database that still needs scores, run only the training command.

2. Start the API in one terminal.

   ```sh
   uv run uvicorn fraudlens.api.app:app --host 127.0.0.1 --port 8000
   ```

3. Start the dashboard in another terminal. Open [FraudLens](http://127.0.0.1:8501), select a transaction, and click **Run investigation**.

   ```sh
   uv run python -m streamlit run dashboard/app.py --server.address 127.0.0.1 --server.port 8501
   ```

The report identifies the offline stub as its generator. The local demo runs without an LLM API key.

| Environment variable | Default |
|---|---|
| `FRAUDLENS_DATABASE_PATH` | `data/paysim.sqlite3` |
| `FRAUDLENS_API_URL` | `http://127.0.0.1:8000` |

## Verify

```sh
uv run pytest -q
```

PaySim data is simulated, and uncalibrated scores support analyst review. The current holdout results and live-provider status are recorded in the [feature tracker](feature.md) and [decision log](decision.md).
