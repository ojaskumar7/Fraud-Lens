"""Train, evaluate, and score PaySim with XGBoost."""

import argparse
import json
import sqlite3
from itertools import accumulate
from pathlib import Path

import numpy as np
import xgboost as xgb
from numpy.typing import NDArray
from pydantic import BaseModel
from sklearn.metrics import average_precision_score, precision_score, recall_score

from fraudlens.data.repository import (
    detection_transaction,
    iter_model_rows,
    replace_detection_results,
    transaction_step_counts,
)
from fraudlens.detection import REVIEW_THRESHOLD
from fraudlens.detection.preprocessing import FEATURE_NAMES, transaction_features
from fraudlens.detection.rules import evaluate_rules


_MODEL_THRESHOLD = REVIEW_THRESHOLD / 100
_THREADS = 4


class DetectionMetrics(BaseModel):
    precision: float
    recall: float
    average_precision: float


class DetectionEvaluation(BaseModel):
    holdout_start_step: int
    train_rows: int
    holdout_rows: int
    train_fraud: int
    holdout_fraud: int
    model: DetectionMetrics
    rules: DetectionMetrics
    combined: DetectionMetrics


def _chronological_split(step_counts: list[tuple[int, int]]) -> tuple[int, int, int]:
    if len(step_counts) < 2:
        raise ValueError("Training requires at least two distinct PaySim steps")
    total = sum(count for _, count in step_counts)
    train_sizes = accumulate(count for _, count in step_counts[:-1])
    holdout_steps = (step for step, _ in step_counts[1:])
    train_size, holdout_step = min(
        zip(train_sizes, holdout_steps, strict=True),
        key=lambda candidate: abs(5 * candidate[0] - 4 * total),
    )
    return train_size, holdout_step, total


def _review_scores(
    predictions: NDArray[np.float32], rule_matches: NDArray[np.bool_]
) -> NDArray[np.float64]:
    return np.maximum(predictions.astype(np.float64) * 100, rule_matches * REVIEW_THRESHOLD)


def _metrics(
    labels: NDArray[np.uint8],
    scores: NDArray[np.floating] | NDArray[np.bool_],
    threshold: float,
) -> DetectionMetrics:
    selected = scores >= threshold
    return DetectionMetrics(
        precision=float(precision_score(labels, selected, zero_division=0)),
        recall=float(recall_score(labels, selected)),
        average_precision=float(average_precision_score(labels, scores)),
    )


def train_and_score(database_path: Path) -> DetectionEvaluation:
    """Fit on earlier steps, evaluate later steps, and score the full snapshot."""
    with detection_transaction(database_path) as connection:
        train_size, holdout_step, total = _chronological_split(
            transaction_step_counts(connection)
        )
        features = np.empty((total, len(FEATURE_NAMES)), dtype=np.float32)
        labels = np.empty(total, dtype=np.uint8)
        transaction_ids = np.empty(total, dtype=np.int64)
        findings_json: list[str | None] = []
        for index, row in enumerate(iter_model_rows(connection)):
            features[index] = transaction_features(row)
            labels[index] = row["is_fraud"]
            transaction_ids[index] = row["id"]
            findings = evaluate_rules(row)
            findings_json.append(
                json.dumps([finding.model_dump() for finding in findings]) if findings else None
            )

        train_labels = labels[:train_size]
        holdout_labels = labels[train_size:]
        train_fraud = int(np.count_nonzero(train_labels))
        holdout_fraud = int(np.count_nonzero(holdout_labels))
        if not 0 < train_fraud < len(train_labels):
            raise ValueError("The training partition must contain both fraud and non-fraud rows")
        if not 0 < holdout_fraud < len(holdout_labels):
            raise ValueError("The holdout partition must contain both fraud and non-fraud rows")

        training = xgb.DMatrix(
            features[:train_size], label=train_labels, feature_names=list(FEATURE_NAMES),
            nthread=_THREADS,
        )
        model = xgb.train(
            {
                "objective": "binary:logistic",
                "tree_method": "hist",
                "max_depth": 4,
                "eta": 0.1,
                "scale_pos_weight": (train_size - train_fraud) / train_fraud,
                "seed": 42,
                "nthread": _THREADS,
            },
            training,
            num_boost_round=50,
        )
        predictions = model.inplace_predict(features)
        rule_matches = np.fromiter(
            (finding is not None for finding in findings_json), dtype=np.bool_, count=total
        )
        risk_scores = _review_scores(predictions, rule_matches)
        evaluation = DetectionEvaluation(
            holdout_start_step=holdout_step,
            train_rows=train_size,
            holdout_rows=len(holdout_labels),
            train_fraud=train_fraud,
            holdout_fraud=holdout_fraud,
            model=_metrics(holdout_labels, predictions[train_size:], _MODEL_THRESHOLD),
            rules=_metrics(holdout_labels, rule_matches[train_size:], 1),
            combined=_metrics(holdout_labels, risk_scores[train_size:], REVIEW_THRESHOLD),
        )
        score_rows = (
            (int(transaction_id), float(prediction), float(risk_score), evidence)
            for transaction_id, prediction, risk_score, evidence in zip(
                transaction_ids, predictions, risk_scores, findings_json, strict=True
            )
        )
        replace_detection_results(
            connection,
            bytes(model.save_raw(raw_format="ubj")),
            evaluation.model_dump_json(),
            score_rows,
        )
    return evaluation


def main() -> None:
    parser = argparse.ArgumentParser(description="Train, evaluate, and score PaySim transactions.")
    parser.add_argument("database_path", type=Path)
    args = parser.parse_args()
    try:
        evaluation = train_and_score(args.database_path)
    except (OSError, ValueError, sqlite3.Error, xgb.core.XGBoostError) as error:
        parser.exit(1, f"{parser.prog}: error: {error}\n")
    print(evaluation.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
