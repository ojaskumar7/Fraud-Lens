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
