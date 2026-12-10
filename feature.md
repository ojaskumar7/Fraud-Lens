# FraudLens Feature Tracker

## MVP Features

| Feature | Status | Notes |
|---|---|---|
| PaySim ingestion | Completed | Streamed all 6,362,620 rows from `data/paysim.csv`. Tests cover invalid input and rollback. |
| Data preprocessing | Completed | Fixed six-column amount/type schema. Verified all 6,362,620 PaySim rows and tested leakage exclusions. |
| Fraud detection rules | Completed | Pydantic findings for large and zero-value outbound transactions. Verified rule boundaries and both rules on PaySim. |
| XGBoost model | Completed | Trained on 5,069,097 earlier rows and evaluated on 1,293,523 later rows from step 355 onward. |
| Risk scoring | Completed | Persisted 6,362,620 model and review scores. Verified stored predictions and rule evidence. |
| FastAPI backend | Completed | Verified ranked score pagination, stub investigations, and HTTP errors through FastAPI. |
| SQLite integration | Completed | Verified transaction and account queries, score retrieval, and atomic score replacement. |
| Transaction graph | Completed | Verified two-hop neighborhoods, shared neighbors, review clusters, and transaction references. |
| Investigation Agent | Completed | Verified transaction, history, and risk retrieval through the workflow. |
| Graph Analysis Agent | Completed | Verified connected-account and cluster findings flow into reporting. |
| Reporting Agent | Completed | DeepSeek generated a validated live report through the FastAPI investigation endpoint. |
| LangGraph orchestration | Completed | Verified the fixed three-node sequence and failure propagation. |
| Investigation report | Completed | Offline reports include cited source records, uncertainty, and evidence-linked analyst actions. |
| Streamlit dashboard | Completed | Verified queue pagination, transaction selection, and cited stub reports on desktop and narrow browser viewports. A manual dashboard run also returned a live DeepSeek report. |
| Automated tests | Completed | All 85 tests pass, including OpenRouter model selection and finding validation. |

## Current Development Phase

Task 7 and the final manual check are complete. The local selection-to-report workflow was verified with the offline stub and with DeepSeek through Streamlit.

## Completed Features

- PaySim import and SQLite transaction queries. The full import produced `data/paysim.sqlite3`. SQLite integrity checks and source count comparisons passed.
- Preprocessing and outbound fraud rules. A read-only run verified 6,362,620 feature vectors and matched independent SQL counts of 130,507 large outbound and 16 zero-value outbound transactions.
- XGBoost training and scoring. The model, evaluation, and scores are stored in `data/paysim.sqlite3`. Reloaded predictions and metrics computed independently from the saved scores matched the run output.
- Investigation evidence and transaction graph. `collect_investigation_evidence` retrieves the selected transaction, bounded account histories, and current score and rule evidence. `analyze_transaction_graph` extends that evidence to two hops. Live PaySim checks matched relationship records to SQLite and verified truncation for an account with 113 incoming transactions.
- Offline investigation workflow. Verified source citations in stub reports for two scored PaySim transactions and exercised invalid provider output and failed tool calls in automated tests.
- FastAPI backend. Uvicorn returned two ranked pages from the full PaySim database and generated a cited stub report for the first result.
- Streamlit dashboard. Browser checks against the full scored database exercised the review queue, pagination, investigation, and evidence table on desktop and a 410-pixel viewport.

Run from the repository root with Python 3.12 or newer. Import only if a fresh database is needed. Training replaces the previous score snapshot in the specified database.

```sh
python3 -m fraudlens.data.paysim data/paysim.csv data/paysim.sqlite3
uv run python -m fraudlens.detection.training data/paysim.sqlite3
uv run pytest -q
```

Generate a stub report from the scored PaySim snapshot without an API key.

```sh
uv run python -m fraudlens.agents.workflow data/paysim.sqlite3 6362618
```

Start the local API with the default scored database at `data/paysim.sqlite3`. Set `FRAUDLENS_DATABASE_PATH` before starting the server to use a different snapshot.

```sh
uv run uvicorn fraudlens.api.app:app --host 127.0.0.1 --port 8000
```

Open the interactive API docs at `http://127.0.0.1:8000/docs`.

- `GET /transactions/suspicious` defaults to scores from 50 to 100. It accepts inclusive `min_score` and `max_score`, repeated `transaction_types` values, and `min_amount_cents`. It returns 25 by default and accepts `limit` from 1 to 100. Pass `next_after_id` as `after_id` with the same filters to continue paging.
- `POST /investigations/{transaction_id}` returns a cited report for an existing transaction, using OpenRouter when configured. [Live report setup](README.md#generate-a-live-report)

Start the dashboard in a second terminal. [Local demo setup](README.md)

```sh
uv run python -m streamlit run dashboard/app.py --server.address 127.0.0.1 --server.port 8501
```

The holdout covers steps 355 through 743 and contains 4,258 fraud labels.

| PaySim holdout | Precision | Recall | Average precision |
|---|---:|---:|---:|
| XGBoost at 0.5 | 2.04% | 78.98% | 0.2190 |
| Rules only | 5.17% | 34.43% | 0.0200 |
| Combined at 50 | 2.04% | 78.98% | 0.2190 |

## Known Limitations

- The free Gemma route returned HTTP 429 on four attempts. The verified dashboard setup selects DeepSeek explicitly. [Live report setup](README.md#generate-a-live-report)
- The PaySim data and synthetic fixture represent simulated transactions.
- Review scores are uncalibrated. On this holdout, all rule hits already crossed the model threshold, so the combined score yielded the same metrics.
- Investigation histories include up to 10 transactions per queried account, through the selected transaction. Graph findings describe the two-hop neighborhood sampled under that limit.
- The import is a single snapshot. Loading a changed CSV requires a new database path.
- Recommendations are for analyst review. Payment blocking and autonomous financial decisions are outside scope.

## Next Tasks

The proposed layout keeps the layer boundaries visible. Add each directory when its first feature lands.

```text
fraudlens/
  data/             PaySim ingestion and SQLite access
  detection/        Preprocessing, rules, XGBoost, and scoring
  investigation/    Evidence retrieval and NetworkX analysis
  agents/           Agent nodes, LangGraph state, and report validation
  api/              FastAPI routes and request/response models
dashboard/          Streamlit UI
tests/              Pytest suites and small synthetic fixtures
pyproject.toml      Dependencies and test configuration
decision.md
feature.md
```

| Task | Files or areas | Verification |
|---|---|---|
| 1. Ingest transactions and query account history | `pyproject.toml`, `.gitignore`, `fraudlens/data/`, `tests/` | Import a tiny CSV into temporary SQLite, retrieve a transaction and account history, and reject invalid input. |
| 2. Add preprocessing and deterministic fraud rules | `fraudlens/detection/`, `tests/` | Check repeatable features, leakage exclusions, and rule boundaries. |
| 3. Train XGBoost and persist risk scores | `fraudlens/detection/`, `fraudlens/data/`, `tests/` | Train and score a small fixture, confirm score retrieval, and report held-out precision, recall, and average precision on PaySim when available. |
| 4. Build the transaction graph and evidence tools | `fraudlens/investigation/`, `tests/` | Verify connected accounts, shared neighbors, clusters, and traceable relationship evidence on a hand-built graph. |
| 5. Run the three-agent workflow and validate reports | `fraudlens/agents/`, `tests/` | Verify agent order, report structure, evidence references, invalid output, and failures with a stub provider. Run a live-provider smoke test once configured. |
| 6. Expose transaction selection and investigation through FastAPI | `fraudlens/api/`, `tests/` | Check suspicious transaction listing, valid investigations, unknown IDs, and workflow errors with the FastAPI test client. |
| 7. Connect Streamlit and verify the demo | `dashboard/`, `README.md`, `tests/` | Run the selection-to-report workflow and verify the documented local setup. |
