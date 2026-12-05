# FraudLens Feature Tracker

## MVP Features

| Feature | Status | Notes |
|---|---|---|
| PaySim ingestion | Not Started | Import the CSV into SQLite. |
| Data preprocessing | Not Started | Build reproducible, leakage-aware model inputs. |
| Fraud detection rules | Not Started | Return named signals and supporting evidence. |
| XGBoost model | Not Started | Train and evaluate on a held-out split. |
| Risk scoring | Not Started | Combine model and rule outputs with a documented score interpretation. |
| FastAPI backend | Not Started | Expose suspicious transactions and the investigation workflow. |
| SQLite integration | Not Started | Persist and retrieve transactions, account history, and scores. |
| Transaction graph | Not Started | Use NetworkX to discover connected accounts and supported relationship patterns. |
| Investigation Agent | Not Started | Retrieve transaction, history, and risk evidence. |
| Graph Analysis Agent | Not Started | Return structured findings about connected accounts and clusters. |
| Reporting Agent | Not Started | Generate and validate an evidence-backed report through an LLM. |
| LangGraph orchestration | Not Started | Run the three agents in order with bounded execution. |
| Investigation report | Not Started | Include evidence references, uncertainty, and recommended actions. |
| Streamlit dashboard | Not Started | Select a transaction, run its investigation, and view the report. |
| Automated tests | Not Started | Add Pytest coverage incrementally alongside each milestone. |

## Current Development Phase

Repository discovery and MVP planning. Implementation awaits approval.

## Completed Features

None. The repository was initialized with this tracker and the architecture decision log.

## In Progress

None.

## Blockers

- Implementation approval is pending.
- A full PaySim CSV or acquisition source is needed to verify ingestion and model evaluation on real PaySim data. A small synthetic fixture supports initial development.
- Provider choice and a locally configured API credential are needed for live report verification. Automated workflow tests can use a stub.

## Known Limitations

- The PaySim data and synthetic fixture represent simulated transactions.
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
