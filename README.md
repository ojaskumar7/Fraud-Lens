# FraudLens

FraudLens is a local investigation tool for simulated PaySim transactions. XGBoost and deterministic rules rank candidates for review. A three-agent LangGraph workflow gathers transaction evidence, analyzes connected accounts with NetworkX, and produces a cited report. Streamlit calls FastAPI for the queue and reports.

## Run the local demo

Use Python 3.12 or newer, `uv`, and Bash 4.3 or newer. Run these commands from the repository root.

1. If `data/paysim.sqlite3` already contains scores, continue to step 2. To prepare a fresh snapshot, download the [PaySim dataset from Kaggle](https://www.kaggle.com/datasets/moonknightmarvel/paysim), extract the CSV to `data/paysim.csv`, and run the import and scoring commands below.

   ```sh
   python3 -m fraudlens.data.paysim data/paysim.csv data/paysim.sqlite3
   uv run python -m fraudlens.detection.training data/paysim.sqlite3
   ```

   For an existing imported database that still needs scores, run only the training command.

2. Start FastAPI and Streamlit together.

   ```sh
   ./run.sh
   ```

3. Open [FraudLens](http://127.0.0.1:8501), select a transaction, and click **Run investigation**. Press **Ctrl+C** in the launcher terminal to stop both services.

The report identifies the offline stub as its generator when the API runs without an LLM API key.

Click **Scores below 99** to jump past the highest scores. Open **Queue filters** to combine a custom score range, one or more transaction types, and a minimum amount. **Apply filters** searches the full scored snapshot and starts at page one. **Reset** restores the default score range of 50–100 and clears the other filters.

| Environment variable | Default |
|---|---|
| `FRAUDLENS_DATABASE_PATH` | `data/paysim.sqlite3` |
| `FRAUDLENS_API_URL` | `http://127.0.0.1:8000` |
| `OPENROUTER_API_KEY` | Unset. The API and CLI use the offline stub. |
| `OPENROUTER_MODEL` | `google/gemma-4-31b-it:free` |

## Generate a live report

Set `OPENROUTER_API_KEY` in the Git-ignored `.env` file and run `./run.sh`. The launcher loads the key for FastAPI and selects the paid `deepseek/deepseek-v4.1-flash-1017` model by default.

Each click on **Run investigation** sends candidate findings from the simulated PaySim investigation to the selected OpenRouter model. FraudLens validates the selected finding IDs and assembles the report from local evidence.

To check a live report from the command line, run:

```sh
OPENROUTER_MODEL=deepseek/deepseek-v4.1-flash-1017 uv run --env-file .env python -m fraudlens.agents.workflow data/paysim.sqlite3 6362618
```

## Run the evaluations

```sh
uv run python -m fraudlens.detection.evaluation data/paysim.sqlite3
uv run python -m fraudlens.agents.evaluation data/paysim.sqlite3 docs/evaluation/report-cases.json
```

The detection command reproduces the chronological holdout metrics, including precision and recall at review budgets, PR-AUC, and sensitivity to score ties. The report command checks evidence coverage and timing. It uses the offline provider by default. [Protocol, reference results, and cases](docs/evaluation/README.md)

## Verify

```sh
uv run pytest -q
```

PaySim data is simulated, and uncalibrated scores support analyst review. The current holdout results and live-provider status are recorded in the [feature tracker](feature.md) and [decision log](decision.md).
