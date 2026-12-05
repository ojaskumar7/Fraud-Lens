# FraudLens Feature Tracker

## MVP Features

| Feature | Status | Notes |
|---|---|---|
| PaySim ingestion | Completed | Streamed all 6,362,620 rows from `data/paysim.csv`. Tests cover invalid input and rollback. |
| Data preprocessing | Completed | Fixed six-column amount/type schema. Verified all 6,362,620 PaySim rows and tested leakage exclusions. |
| Fraud detection rules | Completed | Pydantic findings for large and zero-value outbound transactions. Verified rule boundaries and both rules on PaySim. |
| XGBoost model | Not Started | Train and evaluate on a held-out split. |
| Risk scoring | Not Started | Combine model and rule outputs with a documented score interpretation. |
| FastAPI backend | Not Started | Expose suspicious transactions and the investigation workflow. |
| SQLite integration | Completed | Verified row and label counts, transaction lookup, and indexed account history. Score persistence belongs to Task 3. |
| Transaction graph | Not Started | Use NetworkX to discover connected accounts and supported relationship patterns. |
| Investigation Agent | Not Started | Retrieve transaction, history, and risk evidence. |
| Graph Analysis Agent | Not Started | Return structured findings about connected accounts and clusters. |
| Reporting Agent | Not Started | Generate and validate an evidence-backed report through an LLM. |
| LangGraph orchestration | Not Started | Run the three agents in order with bounded execution. |
| Investigation report | Not Started | Include evidence references, uncertainty, and recommended actions. |
| Streamlit dashboard | Not Started | Select a transaction, run its investigation, and view the report. |
| Automated tests | In Progress | All 38 ingestion, lookup, preprocessing, and rule tests pass. Add coverage as later features land. |

## Current Development Phase

Task 2 is complete. Task 3 is the next implementation milestone.

## Completed Features

- PaySim import and SQLite transaction queries. The full import produced `data/paysim.sqlite3`. SQLite integrity checks and source count comparisons passed.
- Preprocessing and outbound fraud rules. A read-only run verified 6,362,620 feature vectors and matched independent SQL counts of 130,507 large outbound and 16 zero-value outbound transactions.

Run from the repository root with Python 3.12 or newer. Choose a new database path when running a separate import.

```sh
python3 -m fraudlens.data.paysim data/paysim.csv data/paysim.sqlite3
uv run pytest -q
```

## In Progress

- Automated tests. The data layer, preprocessing, and rules are covered.

## Blockers

- Provider choice and a locally configured API credential are needed for live report verification. Automated workflow tests can use a stub.

## Known Limitations

- The PaySim data and synthetic fixture represent simulated transactions.
- Rule hits identify transactions for review. The fixed cutoff has yet to be evaluated for detection performance.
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
