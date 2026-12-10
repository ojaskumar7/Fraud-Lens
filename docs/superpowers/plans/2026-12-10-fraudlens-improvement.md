# FraudLens improvement plan

**Goal** — Demonstrate applied ML, transaction analysis, and AI workflow engineering through a reproducible local PaySim investigation. Make it easy to trace a ranked alert from an evaluation result to the underlying events and a defensible next action.

**Architecture** — Keep the existing Python package, SQLite, XGBoost, NetworkX, LangGraph, FastAPI, and Streamlit. Detection and evidence collection stay deterministic. The reporting provider can prioritize validated findings. Use the offline workflow as the default demo and as the comparison for live reporting.

**Scope assumption** — The target is a portfolio-quality proof on simulated transactions. A shared service, real-time intake, and payment decisions have separate requirements. The score is a ranking signal.

## Implementation progress

The queue now has a **Scores below 99** shortcut and custom filters for score range, transaction type, and minimum amount. The evaluation commands reproduce the holdout metrics and run an offline evidence benchmark with an optional live comparison. The baseline and example cases are published. The reviewer study, point-in-time feature experiment, and application of the measured queue index remain follow-up work. [Evaluation commands and results](../../evaluation/README.md)

## Independent assessment

FraudLens already supports the complete local path from import and chronological scoring through a ranked queue and a cited report. The working tree passed all 85 tests, including the existing dashboard edits. The three LangGraph nodes retrieve evidence, analyze the graph, and produce a report. The first two are deterministic, and the live provider selects finding IDs in the third. [Feature tracker](../../../feature.md) · [Workflow](../../../fraudlens/agents/workflow.py)

| Priority | Gap and impact | Evidence |
| --- | --- | --- |
| P0 | The published metrics give one operating point. The queue can look equally plausible with 1,000 or 165,000 candidates, even though those workloads yield sharply different results. | The current evaluator emits precision and recall at a fixed cutoff and average precision. The holdout shows 84.3% precision at 1,000 alerts and 2.04% at the current cutoff. [Evaluation](../../../fraudlens/detection/training.py) |
| P0 | The report contract proves source traceability, while the value to a reviewer is still unmeasured. Generic actions can be identical across substantively different cases. | The saved live report for `6362618` and a fresh offline run had the same findings, citations, and actions. The provider selects IDs, and local templates produce the claims and actions. [Reporting](../../../fraudlens/agents/reporting.py) |
| P0 | The demo can show successful alerts without showing where the ranking breaks. Graph findings and rule hits can look incriminating even when the PaySim label is negative. | The same large-outbound rule matched labeled fraud `6362618` and non-fraud `5336708`. Fraud `6362514` scored 49.92 and missed the queue. [Rules](../../../fraudlens/detection/rules.py) · [Graph](../../../fraudlens/investigation/graph.py) |
| P1 | The detector uses amount and type, which leaves account behavior untested as a prediction signal. A score tie can dominate the top of the queue, and the rule floor added zero holdout alerts or catches. | All 111,902 holdout `TRANSFER` rows passed the cutoff, including 2,129 positives. The highest score was shared by 624 rows across the snapshot. All 28,367 rule hits in the holdout already qualified through the model. [Features](../../../fraudlens/detection/preprocessing.py) · [Ranking](../../../fraudlens/detection/training.py) |
| P1 | Each queue page scans the score table. An indexed snapshot would make browsing substantially more responsive. | The local query plan scanned `risk_scores` and sorted. A temporary copy with `(risk_score DESC, transaction_id DESC)` returned ten identical 25-row pages, with median repository-call time dropping from **186.16 ms to 0.19 ms**. The index added roughly 134 MB and took 14.46 seconds to build in this run. [Queue query](../../../fraudlens/data/repository.py#L145) |
| P2 | Review state and report history are transient. A reviewer can inspect an alert, but the product has no recorded disposition or provenance trail across sessions. | The dashboard stores the selection and report in Streamlit session state. The database has a single current model and score set. [Dashboard](../../../dashboard/app.py) · [Score persistence](../../../fraudlens/data/repository.py#L80) |

## Verified reference baseline

The existing trainer chooses the whole-step boundary nearest an 80/20 split by row count. XGBoost fits on steps **1–354** with **5,069,097 rows and 3,955 fraud labels**, then evaluates steps **355–743** with **1,293,523 rows and 4,258 fraud labels**. That is **0.329%** holdout prevalence. Detection inputs are transaction amount and type. The balance fields, labels, and `isFlaggedFraud` are excluded as features. The same fitted model scores the entire snapshot for the demo. Every metric below uses the later window alone. [Training](../../../fraudlens/detection/training.py) · [Feature schema](../../../fraudlens/detection/preprocessing.py)

| Scoring policy on steps 355–743 | Precision at cutoff | Recall at cutoff | Average precision |
| --- | ---: | ---: | ---: |
| Rules only | 5.17% | 34.43% | 0.0200 |
| XGBoost at 0.5 | 2.04% | 78.98% | 0.2190 |
| Combined at 50 | 2.04% | 78.98% | 0.2190 |

For the combined score, the **trapezoidal area under the precision–recall curve is 0.2522**. Scikit-learn average precision weights each precision by the increase in recall and produces **0.2190**. Name the integration method in charts and tables. The combined cutoff returned **164,933** holdout alerts, of which **3,363** were labeled fraud. The entire demo snapshot has **812,120** scores at or above 50. [Existing metrics](../../../feature.md#completed-features) · [Baseline result stored in SQLite](../../../fraudlens/data/repository.py#L125)

| Review budget across the holdout | Labeled frauds reviewed | Precision | Recall |
| --- | ---: | ---: | ---: |
| Top 100 | 100 | 100.00% | 2.35% |
| Top 1,000 | 843 | 84.30% | 19.80% |
| Top 10,000 | 1,249 | 12.49% | 29.33% |
| Top 16,493 | 1,501 | 9.10% | 35.25% |
| Score ≥ 50 | 3,363 | 2.04% | 78.98% |

Top K is computed across the held-out rows using the dashboard order, descending review score then transaction ID. The first 100 share a single score. Include tie sizes and a tie sensitivity summary so the headline result stays interpretable. For the main **10× workload stretch target**, capture at least 3,363 of the same 4,258 frauds with at most 16,493 reviews on this reference window. For a different window, compare against its own baseline at matched recall. The current ranking captures 1,501 at that budget. Treat the goal as an experiment and publish the measured trade-off. [Ordering](../../../fraudlens/data/repository.py#L168)

## Assessment of the requested improvements

- **Report precision, recall, PR-AUC, and precision at K.** Make this the first deliverable. Precision at K is the headline for a review queue. Pair it with recall at K and the alert count so the reviewer can judge workload and coverage. Publish average precision and trapezoidal PR-AUC with their names. [Current metrics](../../../fraudlens/detection/training.py#L66)
- **Explain the temporal evaluation.** Report the split, class counts, feature availability, threshold-selection window, same-step tie policy, and separation between holdout metrics and the demo’s all-row scores. The observed shift in fraud prevalence from about 0.078% in training to 0.329% in holdout is worth showing. [Split](../../../fraudlens/detection/training.py#L47)
- **Evaluate report utility.** Use the same cases with evidence alone, deterministic reports, and live-assisted reports. Score usefulness and correctness independently. Existing tests cover failure handling and citation integrity, and prompt selection is intentionally bounded. A small blinded comparison is the missing evidence. [Workflow tests](../../../tests/test_workflow.py) · [Provider adapter](../../../fraudlens/agents/openrouter.py)
- **Include detected patterns and investigation evidence.** Show a positive alert, a plausible false alert, and a miss. Demonstrate that an amount rule or shared account warrants a specific evidence check and that the simulation label is available only in retrospective evaluation. [Evidence collection](../../../fraudlens/investigation/evidence.py)

## Verified case examples

These examples came from the current scored database and fresh offline reports. Amounts are PaySim units.

| Case | Evidence | Reviewer question |
| --- | --- | --- |
| **`6362618` · caught fraud** | `CASH_OUT` for 6,311,409.28 at step 743, score 99.24 and a large-outbound rule hit. The same destination received cash-outs from two other origins in `2538742` and `3377561`. Those events occurred at steps 206 and 254 and support a shared-destination observation. | Is the much larger cash-out consistent with that destination’s historical activity? |
| **`6362586` · zero-value rule hit** | Labeled fraud and `CASH_OUT` for zero at step 741, score 68.85. `4902431` and `5117692` are earlier nonzero cash-outs to the same destination. | Does the source record or event type explain the zero amount? |
| **`5336708` · false alert** | `TRANSFER` for 19,953,778.06 at step 374, score 92.85, with the same large-outbound rule. The report flags truncated history for one account. PaySim labels the anchor non-fraud. | Does the available account history support escalation, and what additional context would change that decision? |
| **`6362514` · missed fraud** | `CASH_OUT` for 23,912.20 at step 734, score 49.92 and no rule match. Its report cites `4791501` for related activity. | Would a point-in-time behavior feature move this case up without creating a larger false-positive cohort? |

## Implementation sequence

### 1. Ship a reproducible model evaluation

- [ ] Add `fraudlens/detection/evaluation.py` with a read-only CLI, `python -m fraudlens.detection.evaluation DATABASE`, that reads the stored run and scores. Emit machine-readable metrics with split boundaries, row and class counts, cutoff counts, both PR summaries, and precision and recall at K = 100, 1,000, 10,000, and 16,493. Accept repeatable `--top-k` overrides. Include results by transaction type and the score-tie span at each top-K boundary. Read one consistent SQLite snapshot and fail clearly when scored rows or run metadata are missing. Reuse the current metric logic where possible.
- [ ] Add `tests/test_evaluation.py` with a fixture containing tied scores and an early labeled row. Assert early rows are excluded, ties follow the API order, confusion counts agree with the selected IDs, and the two PR summaries use the specified definitions. Report the actual review count when K exceeds the window. Mark recall and PR summaries unavailable for windows without positives and reject a nonpositive K.
- [ ] Save a compact reference results table and PR curve in `docs/evaluation/`. Include a reproduction command, dataset and run provenance, the train and holdout boundaries, and a queue workload curve. Link the result from `README.md`.
- [ ] **Acceptance** — The command reproduces the cutoff confusion counts, AP, PR-AUC, and top-K counts above from the existing snapshot. `uv run pytest -q tests/test_evaluation.py tests/test_training.py` passes.

### 2. Show where the detector works and where it misses

- [ ] Add `docs/evaluation/cases.md` with the four cases above, observed time order and transaction direction, exact cited IDs, and expected limitations. Use the existing workflow CLI and default offline provider to reproduce each report. Add a compact error analysis with `TRANSFER` versus `CASH_OUT`, rule overlap, and false positives and misses by score band.
- [ ] Add a case manifest of anchor IDs and evidence checks for repeatable comparisons. Freeze a separate seeded evaluation set of 24 cases across caught fraud, false alerts, misses, and true negatives. Sample within each cohort and include both sparse and truncated histories. Keep the illustrative examples separate from any headline utility claim. Use labels to build the evaluation cohorts. Give reviewers and reporting providers the evidence available at the selected transaction.
- [ ] **Acceptance** — Each published claim resolves to a source record at or before its anchor in `(step, id)` order. The case write-ups distinguish related activity from an established transaction pattern or fraud label. An offline walkthrough reproduces the four cases even when OpenRouter is unavailable.

### 3. Measure report usefulness and improve evidence where it matters

- [ ] Compare three presentations on the frozen case set. Use raw transaction and cited graph/timeline evidence, the existing deterministic report, and the live OpenRouter report with the same candidate evidence. Record provider/model identity, prompt and case-set versions, valid-output rate, latency, and billed cost when available. Record an unavailable live variant separately.
- [ ] Use at least two reviewers where available, with provider identity hidden and presentation order counterbalanced. Give the same task for every case. Ask the reviewer to identify why the case is flagged or missed, cite supporting records, and choose a next evidence check. Score citation correctness, coverage of a case-specific evidence checklist, actionability, time, and reviewer disagreement. Record the sample size and use this as a small comparative study.
- [ ] Inspect missed checklist items before changing the workflow. A likely first improvement is to expose structured rule values and a direction-aware timeline, and tie the action to the rule or relationship that triggered it. Implement only gaps the rubric identifies, extending `fraudlens/agents/reporting.py`, `dashboard/app.py`, and the existing investigation types. Preserve the five supporting-finding limit and local citation validation. Add regression tests in `tests/test_workflow.py` and `tests/test_dashboard.py` for any new evidence and provider failure behavior. Use an explicit offline option when the live route is unavailable.
- [ ] **Acceptance** — All displayed citations resolve and support the associated claim. Target a 30% reduction in median time to a correct, evidence-backed next action compared with raw evidence, while preserving checklist accuracy. Show the live variant as the default only when it measurably improves evidence coverage or actionability at an acceptable cost. Publish equivalent or worse results too.

### 4. Test one point-in-time detection improvement

- [ ] Keep the current amount/type XGBoost and rules as baselines. Add prior-step origin and destination activity features in `fraudlens/detection/preprocessing.py`, supported by a chronologically ordered query in `fraudlens/data/repository.py`. Start with 24-step transaction counts and outgoing amount totals, split by account role as appropriate. Calculate features before making the current step visible. Keep labels, flagged-fraud status, raw IDs, and balance fields out of model inputs. Add a fixture showing that changing same-step or later records leaves an earlier feature vector unchanged.
- [ ] Train on steps 1–300 and compare candidates or pick review budgets on steps 301–354. Those windows contain 3,401 and 554 fraud labels respectively. Freeze the feature set and selection policy, refit on steps 1–354, and compare once on the historical reference window 355–743 using the same split and operating points as the baseline. The reference window has already been inspected, so describe it as a retrospective comparison. Use a fresh dataset or simulation run before claiming generalization.
- [ ] Quantify the incremental coverage of rule hits and the ranking value of new features at matched budgets. Version the comparison artifacts and keep the currently scored demo snapshot available for comparison. If the new signal helps, show one case where it moves a fraud up and a false alert down, with the corresponding point-in-time evidence.
- [ ] **Acceptance** — Publish both models at matched K and matched recall, with counts and slices. For the reference demo, adopt the new detector only if it catches more labeled frauds at K = 16,493 and at least as many at K = 1,000 and K = 10,000. Report progress against the 10× workload objective even if the experiment falls short. `uv run pytest -q tests/test_detection.py tests/test_training.py tests/test_evaluation.py` passes.

### 5. Package the demo and remove the measured queue bottleneck

- [ ] Put a short review walkthrough in `README.md` that points to the evaluation curve and case examples, identifies the model and rules, and shows the evidence-to-report flow in the existing dashboard. Link the report utility results. Add an offline CI job for `uv run --locked pytest -q` using synthetic fixtures and run the four-case snapshot walkthrough separately.
- [ ] Extend score persistence in `fraudlens/data/repository.py` to create the review-order index for fresh databases and provide a documented upgrade path for existing snapshots. Keep the cutoff, cursor contract, and sort order. Benchmark the first page and deep pages on the full snapshot. The prototype measured the first ten pages, so check whether the nullable cursor predicate still scans earlier matches for deep pages. If needed, use a direct tuple bound for subsequent pages and preserve tied-score paging tests in `tests/test_api.py`.
- [ ] **Acceptance** — The indexed queue returns the same candidate IDs and cursors. Target at least 10× lower median local page-query latency on the same snapshot, and record index size, build time, and deep-page results. A reviewer following the README can reproduce the evidence demo with the saved baseline and an offline provider.

## Scope after the portfolio demo

Persist analyst dispositions and report provenance if the demo becomes a workflow people use repeatedly. At that point, bind findings and decisions to a transaction snapshot and model run, protect concurrent writes, and keep PaySim labels separate from reviewer feedback. Revisit online intake, shared access controls, and provider data handling when there is a concrete integration or deployment target. [Current dashboard state](../../../dashboard/app.py) · [Local launch](../../../run.sh)

The checks for this review used the existing snapshot, the working-tree tests, offline reports, and the saved DeepSeek example. The review did not retrain the detector, make a new live provider call, or run a reviewer study. The indexing experiment measured local repository calls on a disposable copy, so it does not measure end-to-end dashboard latency.
