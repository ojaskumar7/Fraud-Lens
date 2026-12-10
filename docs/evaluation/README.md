# FraudLens evaluation

## Detection

```sh
uv run python -m fraudlens.detection.evaluation data/paysim.sqlite3
uv run python -m fraudlens.detection.evaluation data/paysim.sqlite3 --top-k 100 --top-k 1000 --include-curves
```

The evaluator reads the saved model metadata, labels, and scores within one SQLite read transaction. It reports the model hash, feature names, split counts, and results for XGBoost, rules alone, and the combined score. It checks the holdout counts against the stored run and rejects missing scores. `--include-curves` emits precision, recall, and thresholds for plotting. Use repeated `--top-k` options to compare review budgets.

The trainer split PaySim at the nearest whole-step boundary to 80% of rows. It fit XGBoost on steps **1–354** with **5,069,097** transactions and **3,955** fraud labels. Evaluation used steps **355–743** with **1,293,523** transactions and **4,258** fraud labels, a prevalence of **0.329%**. Only amount and type enter the model. Balance fields, the fraud label, and `isFlaggedFraud` stay out of its feature vector. The demo displays scores from the full snapshot, while the evaluation reads only the holdout. [Training implementation](../../fraudlens/detection/training.py)

| Combined score | Reviewed | Fraud caught | Precision | Recall |
| --- | ---: | ---: | ---: | ---: |
| Top 100 | 100 | 100 | 100.00% | 2.35% |
| Top 1,000 | 1,000 | 843 | 84.30% | 19.80% |
| Top 10,000 | 10,000 | 1,249 | 12.49% | 29.33% |
| Top 16,493 | 16,493 | 1,501 | 9.10% | 35.25% |
| Score ≥ 50 | 164,933 | 3,363 | 2.04% | 78.98% |

Combined average precision was **0.2190** and trapezoidal PR-AUC was **0.2522**. Average precision weights each precision level by the increase in recall. Trapezoidal PR-AUC linearly interpolates between adjacent points. Top K follows the queue order of score descending, then transaction ID descending. At K = 1,000 the boundary ties **5,821** rows, giving a possible precision range of **78.1%–86.8%** under different within-tie orderings. Precision is undefined when no alerts are returned, and recall and PR summaries are undefined when there are no positive labels. Undefined metrics appear as `null`.

## Investigation reports

```sh
uv run python -m fraudlens.agents.evaluation data/paysim.sqlite3 docs/evaluation/report-cases.json
```

The five example cases cover caught fraud, a false alert, a miss, and a true negative. Each expected finding passes only when the report includes its evidence ID and every required source transaction. The benchmark separately counts valid reports and flags citations after the selected transaction in `(step, id)` order. The offline reference run produced five valid reports and covered all eleven expected findings. These are illustrative, hand-selected cases. [Case manifest](report-cases.json) · [Benchmark implementation](../../fraudlens/agents/evaluation.py)

| Transaction | PaySim outcome and corroborating evidence |
| --- | --- |
| `6362618` | Large cash-out and labeled fraud. Earlier cash-outs `2538742` and `3377561` share its destination. |
| `6362586` | Zero-value cash-out and labeled fraud. `4902431` and `5117692` were earlier nonzero cash-outs to the same destination. |
| `5336708` | False alert with a 92.85 score and large-outbound rule hit. `4384350` is an earlier transfer to its destination, and one account history is truncated. |
| `6362514` | Missed fraud with a 49.92 score. The investigation links it to `4791501`. |
| `6362320` | Non-fraud payment with a 0.33 score. The sampled report contains the anchor and the stored score. |

To compare live and offline evidence coverage on the same cases, use `--include-live` with `OPENROUTER_API_KEY` and an explicit `OPENROUTER_MODEL` in the environment. This makes one provider call per case. The benchmark records model identity, manifest hash, evidence coverage, and median elapsed time.

For a reviewer study, freeze a seeded case set across all four outcomes and hide the provider identity and PaySim labels. Compare raw evidence, deterministic reports, and live reports in counterbalanced order. Ask each reviewer to cite evidence and choose a defensible next check. Record citation correctness, case-specific evidence coverage, time to a correct next action, and reviewer disagreements. The automated benchmark measures evidence coverage on the named cases. Reviewer utility requires this separate study. [Improvement plan](../superpowers/plans/2026-12-10-fraudlens-improvement.md)
