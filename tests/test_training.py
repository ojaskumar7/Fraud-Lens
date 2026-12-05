import csv
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import numpy as np
import pytest
from xgboost import Booster, DMatrix

from fraudlens.data.paysim import PAYSIM_COLUMNS, import_paysim
from fraudlens.data.repository import get_transaction
from fraudlens.detection.preprocessing import FEATURE_NAMES, transaction_features


@pytest.fixture
def training_database(tmp_path: Path) -> Path:
    # Shuffle the source order so splitting by transaction ID would mix hours.
    rows = [
        (4, "TRANSFER", 0, 1),
        (1, "PAYMENT", 20, 0),
        (3, "TRANSFER", 0, 1),
        (2, "PAYMENT", 20, 0),
        (4, "TRANSFER", 0, 0),
        (3, "PAYMENT", 20, 0),
        (1, "TRANSFER", 0, 1),
        (2, "TRANSFER", 0, 1),
        (3, "PAYMENT", 20, 0),
        (4, "PAYMENT", 20, 0),
    ]
    source = tmp_path / "paysim.csv"
    with source.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(PAYSIM_COLUMNS)
        for step, kind, amount, is_fraud in rows:
            writer.writerow([step, kind, amount, "C1", 0, 0, "C2", 0, 0, is_fraud, 0])
    database = tmp_path / "paysim.sqlite3"
    import_paysim(source, database)
    return database


def test_training_cli_evaluates_later_steps_and_persists_reloadable_model(training_database):
    from fraudlens.data.repository import get_detection_run, get_risk_score

    assert get_detection_run(training_database) is None
    assert get_risk_score(training_database, 1) is None

    result = subprocess.run(
        [sys.executable, "-m", "fraudlens.detection.training", str(training_database)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    metrics = json.loads(result.stdout)
    assert metrics["holdout_start_step"] == 4
    assert metrics["train_rows"] == 7
    assert metrics["holdout_rows"] == 3
    assert metrics["train_fraud"] == 3
    assert metrics["holdout_fraud"] == 1
    assert metrics["rules"] == {"precision": 0.5, "recall": 1, "average_precision": 0.5}
    for key in ("model", "combined"):
        assert set(metrics[key]) == {"precision", "recall", "average_precision"}
        assert all(0 <= value <= 1 for value in metrics[key].values())

    run = get_detection_run(training_database)
    assert run is not None
    assert json.loads(run["evaluation_json"]) == metrics
    model = Booster(model_file=bytearray(run["model_ubj"]))
    assert model.feature_names == list(FEATURE_NAMES)
    ids = range(1, 11)
    expected_scores = model.predict(DMatrix(
        np.asarray([transaction_features(get_transaction(training_database, i)) for i in ids]),
        feature_names=list(FEATURE_NAMES),
    ))
    for transaction_id, expected in zip(ids, expected_scores, strict=True):
        score = get_risk_score(training_database, transaction_id)
        assert score["model_score"] == pytest.approx(float(expected))
        findings = json.loads(score["rule_findings_json"]) if score["rule_findings_json"] else []
        assert score["risk_score"] == pytest.approx(
            max(100 * float(expected), 50 if findings else 0)
        )
    assert json.loads(get_risk_score(training_database, 1)["rule_findings_json"]) == [{
        "rule_id": "zero_value_outbound",
        "transaction_id": 1,
        "evidence": {"transaction_type": "TRANSFER", "amount_cents": 0},
    }]
    assert get_risk_score(training_database, 11) is None


def test_review_score_preserves_model_order_and_adds_rule_floor():
    from fraudlens.detection.training import _review_scores

    predictions = np.array([0.124, 0.125, 0.75, 1.0], dtype=np.float32)
    matches = np.array([False, True, True, False])

    assert _review_scores(predictions, matches) == pytest.approx([12.4, 50, 75, 100])


def test_training_rejects_a_holdout_missing_a_class(training_database):
    from fraudlens.data.repository import get_detection_run
    from fraudlens.detection.training import train_and_score

    with closing(sqlite3.connect(training_database)) as db, db:
        db.execute("UPDATE transactions SET is_fraud = 0 WHERE step = 4")

    with pytest.raises(ValueError, match="holdout.*both"):
        train_and_score(training_database)

    assert get_detection_run(training_database) is None


def test_retraining_is_reproducible_and_rolls_back_if_persistence_fails(training_database):
    from fraudlens.data.repository import get_detection_run, get_risk_score
    from fraudlens.detection.training import train_and_score

    first_evaluation = train_and_score(training_database)
    first_score = dict(get_risk_score(training_database, 1))
    assert train_and_score(training_database) == first_evaluation
    assert dict(get_risk_score(training_database, 1)) == first_score
    previous_run = dict(get_detection_run(training_database))

    with closing(sqlite3.connect(training_database)) as db, db:
        db.execute("""
            CREATE TRIGGER reject_score BEFORE INSERT ON risk_scores
            WHEN NEW.transaction_id = 2
            BEGIN SELECT RAISE(ABORT, 'score rejected'); END
        """)

    with pytest.raises(sqlite3.IntegrityError, match="score rejected"):
        train_and_score(training_database)

    assert dict(get_detection_run(training_database)) == previous_run
    assert dict(get_risk_score(training_database, 1)) == first_score
    with closing(sqlite3.connect(training_database)) as db:
        assert db.execute("SELECT count(*) FROM risk_scores").fetchone() == (10,)


def test_training_missing_database_does_not_create_file(tmp_path):
    from fraudlens.detection.training import train_and_score

    database = tmp_path / "missing.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        train_and_score(database)
    assert not database.exists()
