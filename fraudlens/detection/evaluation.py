"""Recompute detection metrics on the stored chronological PaySim holdout."""

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from sklearn.metrics import auc, average_precision_score, precision_recall_curve

from fraudlens.data.repository import read_scored_holdout
from fraudlens.detection import REVIEW_THRESHOLD
from fraudlens.detection.preprocessing import FEATURE_NAMES


DEFAULT_TOP_K = (100, 1000, 10000, 16493)
_ROWS = np.dtype([
    ("id", np.int64), ("step", np.int64), ("transaction_type", "U8"), ("is_fraud", np.bool_),
    ("model_score", np.float64), ("risk_score", np.float64), ("rule_hit", np.bool_),
])


def _review_counts(alerts: int, caught: int, fraud: int, rows: int) -> dict:
    return {
        "alerts": alerts,
        "true_positives": caught,
        "false_positives": alerts - caught,
        "false_negatives": fraud - caught,
        "true_negatives": rows - fraud - (alerts - caught),
        "precision": caught / alerts if alerts else None,
        "recall": caught / fraud if fraud else None,
    }


def _at_cutoff(labels: NDArray, selected: NDArray) -> dict:
    return _review_counts(int(selected.sum()), int(labels[selected].sum()), int(labels.sum()), len(labels))


def _ranking_metrics(
    rows: NDArray, scores: NDArray, cutoff: float, top_ks: tuple[int, ...], include_curves: bool
) -> dict:
    labels = rows["is_fraud"]
    fraud = int(labels.sum())
    result = {
        "cutoff": cutoff,
        "at_cutoff": _at_cutoff(labels, scores >= cutoff),
        "average_precision": None,
        "pr_auc_trapezoidal": None,
        "top_k": {},
    }
    if fraud:
        precision, recall, thresholds = precision_recall_curve(labels, scores)
        result["average_precision"] = float(average_precision_score(labels, scores))
        result["pr_auc_trapezoidal"] = float(auc(recall, precision))
        if include_curves:
            result["pr_curve"] = {
                "precision": precision.tolist(), "recall": recall.tolist(), "thresholds": thresholds.tolist(),
            }

    order = np.lexsort((-rows["id"], -scores))
    sorted_labels = labels[order]
    sorted_neg_scores = -scores[order]
    cumulative = np.cumsum(sorted_labels, dtype=np.int64)
    for k in top_ks:
        reviewed = min(k, len(rows))
        boundary = sorted_neg_scores[reviewed - 1]
        first, last = sorted_neg_scores.searchsorted(boundary), sorted_neg_scores.searchsorted(boundary, "right")
        caught = int(cumulative[reviewed - 1])
        above = int(cumulative[first - 1]) if first else 0
        tied_fraud = int(cumulative[last - 1]) - above
        slots = reviewed - int(first)
        tied = int(last - first)
        result["top_k"][str(k)] = {
            **_review_counts(reviewed, caught, fraud, len(rows)),
            "boundary_score": float(-boundary),
            "boundary_tie_size": tied,
            "precision_tie_range": [
                (above + max(0, slots - (tied - tied_fraud))) / reviewed,
                (above + min(slots, tied_fraud)) / reviewed,
            ],
        }
    return result


def evaluate_snapshot(
    database_path: Path, *, top_ks: tuple[int, ...] = DEFAULT_TOP_K, include_curves: bool = False
) -> dict:
    """Evaluate all three scoring policies on the same holdout, using the queue's tie order."""
    if any(k < 1 for k in top_ks):
        raise ValueError("Review budgets must be positive integers.")

    with read_scored_holdout(database_path) as (metadata, model, stored_rows):
        rows = np.fromiter(map(tuple, stored_rows), dtype=_ROWS)
    if not len(rows):
        raise ValueError("The detection run has an empty holdout.")
    if not np.isfinite(rows["risk_score"]).all() or not np.isfinite(rows["model_score"]).all():
        raise ValueError("At least one holdout transaction is missing a stored score.")

    labels = rows["is_fraud"]
    fraud = int(labels.sum())
    if len(rows) != metadata.get("holdout_rows") or fraud != metadata.get("holdout_fraud"):
        raise ValueError("The holdout counts do not match the stored detection run.")

    model_score, combined, rule_hits = rows["model_score"], rows["risk_score"], rows["rule_hit"]
    model_cutoff = REVIEW_THRESHOLD / 100
    kinds = rows["transaction_type"]
    return {
        "model_sha256": hashlib.sha256(model).hexdigest(),
        "features": list(FEATURE_NAMES),
        "training": {"through_step": metadata["holdout_start_step"] - 1,
                     "rows": metadata["train_rows"], "fraud": metadata["train_fraud"]},
        "holdout": {"step_range": [int(rows["step"].min()), int(rows["step"].max())],
                    "rows": len(rows), "fraud": fraud, "fraud_prevalence": fraud / len(rows)},
        "tie_break": "transaction_id descending",
        "model": _ranking_metrics(rows, model_score, model_cutoff, top_ks, include_curves),
        "rules": _ranking_metrics(rows, rule_hits.astype(np.float64), 1, top_ks, include_curves),
        "combined": _ranking_metrics(rows, combined, REVIEW_THRESHOLD, top_ks, include_curves),
        "rule_only_alerts": _at_cutoff(labels, rule_hits & (model_score < model_cutoff)),
        "by_transaction_type": {
            kind: _at_cutoff(labels[kinds == kind], combined[kinds == kind] >= REVIEW_THRESHOLD)
            for kind in np.unique(kinds).tolist()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database_path", type=Path)
    parser.add_argument("--top-k", action="append", type=int, help="Review budget. Repeat to compare budgets.")
    parser.add_argument("--include-curves", action="store_true", help="Include precision-recall curve coordinates.")
    args = parser.parse_args()
    try:
        result = evaluate_snapshot(
            args.database_path, top_ks=tuple(args.top_k or DEFAULT_TOP_K), include_curves=args.include_curves,
        )
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        parser.exit(1, f"{parser.prog}: error: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
