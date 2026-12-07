# Architecture Decision Log

## ADR-001 — Keep the MVP in a modular monolith

**Date** — 2026-12-05

**Context** — FraudLens needs a local investigation workflow that can be built, run, and tested incrementally.

**Decision** — Keep data access, detection, investigation tools, agents, and the FastAPI layer in one Python package. Streamlit calls the FastAPI endpoints. SQLite stores transaction data and scores, and NetworkX analyzes transaction relationships.

**Alternatives considered** — Separate services for each layer, or direct Streamlit access to database and model internals.

**Reasoning** — A single backend keeps integration and local setup simple. The API gives the dashboard a stable contract. SQLite and NetworkX support local relational queries and graph analysis with minimal infrastructure.

**Trade-offs** — SQLite has limited concurrent write capacity, and NetworkX graph size is constrained by process memory.

**Consequences** — Put SQL in the data layer and keep graph analysis in the investigation layer. Size the graph analysis for the MVP workload and verify the limits with representative data.

## ADR-002 — Run three evidence-grounded agents in a bounded workflow

**Date** — 2026-12-05

**Context** — An analyst needs an explainable report for a selected transaction, and source records must remain authoritative.

**Decision** — Use LangGraph to run the Investigation Agent, Graph Analysis Agent, and Reporting Agent in that order. Python queries and calculates evidence. Agents exchange structured findings through shared state. The Reporting Agent uses Gemini or OpenAI to synthesize a structured report with evidence references, uncertainty, and recommendations for analyst review.

**Alternatives considered** — An open-ended tool-calling loop, or purely templated reports.

**Reasoning** — A fixed sequence bounds execution and makes failures easier to reproduce. Structured evidence gives report validation a concrete source of transaction and relationship facts.

**Trade-offs** — A fixed sequence limits adaptive exploration. Live report generation depends on provider availability and requires validation of model output.

**Consequences** — Give retrieved evidence stable IDs, validate model response structure and references, and surface failed tool calls or invalid output explicitly. Test with a stub provider and verify live generation separately. Investigation reports support human review.

## ADR-003 — Store PaySim as an atomic transaction snapshot

**Date** — 2026-12-05

**Context** — PaySim provides transaction rows without unique IDs. FraudLens needs stable local references, exact monetary values, and fast account lookups.

**Decision** — Stream PaySim records into SQLite in one transaction. Use the input record order for local transaction IDs, store amounts and balances as integer cents, and index both account columns. Refuse a second import into an existing transaction table.

**Alternatives considered** — Load the entire CSV into memory before writing, or commit batches and resume partial imports. SQLite floating-point values were also considered for money.

**Reasoning** — Streaming bounds memory usage. A single commit keeps the dataset consistent if validation or storage fails. Integer cents preserve exact PaySim values, including those written in scientific notation.

**Trade-offs** — An import holds the SQLite write lock until its indexes are built and the transaction commits. A failed import must restart from the beginning.

**Consequences** — Transaction IDs are reproducible when importing the same records in the same order into a fresh database. Import a changed dataset into a different database so existing transaction references remain valid.

## ADR-004 — Use transaction-time inputs for PaySim detection

**Date** — 2026-12-05

**Context** — FraudLens needs a reproducible feature schema for training and scoring, plus rules whose findings an analyst can trace back to a transaction.

**Decision** — Encode amount in cents and transaction type as five binary indicators in a fixed order. Keep the fraud label separate for supervised training. Use amount and type for two outbound heuristics. A cash-out or transfer matches when its amount is zero or at least 1,000,000 PaySim units. Return each hit as a Pydantic finding with a transaction ID and the values used by the rule.

**Alternatives considered** — Derive model features from PaySim balances, fit a categorical encoder on the training set, or use the dataset's built-in fraud flag as a detector.

**Reasoning** — PaySim cancels transactions detected as fraudulent, and its documentation advises against using the four balance fields for detection. The type vocabulary is fixed, so training and scoring can share an encoder that requires no fitting. Amount and type support the initial rules independently of the labels. [PaySim dataset notes](https://www.kaggle.com/ealaxi/paysim1/metadata)

**Trade-offs** — The model gives up simulated timing, identity, and balance signals. The outbound cutoff is a fixed heuristic whose usefulness requires evaluation.

**Consequences** — Keep balances, the existing fraud flag, IDs, and simulation step out of the model vector. Use step as metadata for a chronological evaluation split. Treat rule hits as review evidence and measure their performance separately from model predictions.

## ADR-005 — Evaluate chronologically and persist a single scored snapshot

**Date** — 2026-12-05

**Context** — The model must generalize to later PaySim transactions. Investigators need to see the model output and the rule evidence behind a stored score.

**Decision** — Use the whole-hour boundary closest to an 80/20 row split. Fit a seeded CPU histogram XGBoost model on earlier hours and weight fraud examples using the class ratio in training only. Evaluate model, rules, and combined scores on later hours. The review score is 100 times the model output, with a floor of 50 when a rule matches. Store the model, evaluation, and every transaction score together in one SQLite transaction.

**Alternatives considered** — Randomize the train/test split, learn how to blend rules and the model, or save model artifacts separately from SQLite.

**Reasoning** — A chronological holdout tests prediction on later transactions and keeps all records from a simulation hour in one partition. A rule floor makes the reason for crossing the review threshold explicit. One database commit keeps scores, evidence, and the corresponding model consistent on a failed run.

**Trade-offs** — The model output is class-weighted and uncalibrated. The fixed floor can raise recall at the cost of precision. SQLite holds a write lock for the training run, and retraining replaces the previous successful snapshot.

**Consequences** — Measure precision and recall at model score 0.5 and review score 50, and report average precision across thresholds. Use stored scores for analyst triage. Scores for training rows are in-sample. Use the time holdout for performance claims.

## ADR-006 — Build a bounded point-in-time graph for each investigation

**Date** — 2026-12-05

**Context** — Investigators need connected-account evidence from a dataset with millions of transactions. Evidence must remain traceable and fit within a bounded investigation.

**Decision** — Start with the selected transaction's endpoints and expand through their direct neighbors. Read up to 10 recent transactions per account through the selected step and transaction ID. Keep one directed multigraph edge per observed transaction. Use an undirected view to find shared neighbors, hop distances, and connected groups in the 2-core, where each account has at least two distinct neighbors within that core.

**Alternatives considered** — Build a global graph in memory, query unbounded account histories, or reduce repeated transactions to one relationship before analysis.

**Reasoning** — Indexed local reads bound the size of the NetworkX graph. The selected record provides a reproducible cutoff, and each edge retains its transaction ID and direction so a report can cite the actual transfer. Distinct-neighbor clusters highlight locally linked groups for review.

**Trade-offs** — The neighborhood can omit older activity and more distant accounts. Within a PaySim hour, CSV order provides a deterministic sequence with hour-level time resolution. Shared neighbors and clusters can occur in ordinary activity.

**Consequences** — Report which account histories hit the limit and include transaction records for graph findings. Keep simulator fraud labels out of the evidence payload. Treat each cluster as an observed pattern for analyst review.

## ADR-007 — Let the reporting provider select grounded findings

**Date** — 2026-12-05

**Context** — Investigation reports need useful prioritization, citations, uncertainty, and analyst recommendations. The offline workflow must be testable before a live LLM provider is configured.

**Decision** — Run the three LangGraph nodes in a fixed sequence with one provider call and a deterministic stub by default. Build candidate facts from retrieved evidence. The provider selects up to five supporting finding IDs. Python validates those selections and assembles the report with the selected transaction, cited source records, uncertainty, and evidence-linked actions.

**Alternatives considered** — Accept provider-written prose after checking its citation IDs, or require a live provider for all report generation.

**Reasoning** — A citation can refer to a real transaction while the accompanying prose misstates it. Restricting output to known finding IDs keeps factual text auditable and lets offline tests exercise the same validation path as a future provider. The report records whether it came from the stub.

**Trade-offs** — The provider can prioritize available facts and cannot add new factual observations. New finding types require deterministic evidence handling.

**Consequences** — Unknown, repeated, and malformed finding selections fail explicitly. The workflow disables external tracing for transaction data. With `OPENROUTER_API_KEY` set, the API and CLI send candidate findings to OpenRouter and apply the same selection validation.

## ADR-008 — Expose ranked review and on-demand investigation over HTTP

**Date** — 2026-12-05

**Context** — The dashboard needs to browse scored review candidates and request an investigation using a stable local HTTP contract.

**Decision** — Expose a FastAPI list of transactions at the existing review threshold and a POST endpoint for a selected transaction's report. Order candidates by descending risk score and transaction ID, and use the last returned ID to continue paging. Resolve the cursor and its page inside one SQLite read transaction. Select the reporting provider when the API starts.

**Alternatives considered** — Return every flagged transaction, use row offsets for pagination, or have Streamlit query SQLite and invoke the agents directly.

**Reasoning** — A bounded page keeps responses small. The score and ID together make ties deterministic and let clients resume without scanning an increasing offset. FastAPI validates requests and gives the dashboard a documented boundary around SQLite and the agents.

**Trade-offs** — Pages reflect the current scored snapshot, so retraining can change positions between requests. The local API returns reports synchronously, which suits the bounded stub workflow. On the current schema, SQLite scans the scores and joins only the requested page to transaction details.

**Consequences** — Keep the review threshold shared with detection, restart pagination after retraining, and return stable errors for invalid cursors, unknown transactions, and workflow failures. Run the MVP API on loopback and configure the SQLite path through `FRAUDLENS_DATABASE_PATH`.

## ADR-009 — Keep dashboard state per session and use the API contract

**Date** — 2026-12-05

**Context** — The dashboard needs to retain a selected candidate and report across Streamlit reruns and handle an unavailable API.

**Decision** — Keep the current queue page, cursors, and report in the browser session's Streamlit state. Use FastAPI's typed response contracts to validate HTTP results. Fetch another page only on navigation or refresh, and generate a report only on an explicit investigation action.

**Alternatives considered** — Query SQLite from Streamlit, use a shared process cache, or refetch the queue on every rerun.

**Reasoning** — The HTTP boundary keeps the same ranking and report validation for all clients. Per-session state avoids cross-session report reuse and repeated API calls while a user reads or selects a candidate.

**Trade-offs** — A loaded page stays fixed until navigation or refresh. The dashboard depends on the configured API being reachable.

**Consequences** — Successful paging or refresh clears selection and report state. Failed page loads preserve the previous queue and surface an error. Display reports only for their transaction, and clear a previous report when rerunning its investigation.
