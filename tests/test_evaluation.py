import json

import pytest

from fraudlens.data.paysim import PAYSIM_COLUMNS, import_paysim
from fraudlens.data.repository import detection_transaction, replace_detection_results


@pytest.fixture
def scored_holdout(tmp_path):
    source = tmp_path / "transactions.csv"
    source.write_text(
        ",".join(PAYSIM_COLUMNS) + "\n"
        "1,TRANSFER,1,A,0,0,B,0,0,1,0\n"
        "2,TRANSFER,2,A,0,0,B,0,0,1,0\n"
        "2,TRANSFER,3,C,0,0,D,0,0,0,0\n"
        "3,CASH_OUT,4,B,0,0,D,0,0,1,0\n"
        "3,PAYMENT,5,A,0,0,B,0,0,0,0\n",
        encoding="utf-8",
    )
    database = tmp_path / "transactions.sqlite3"
    import_paysim(source, database)
    with detection_transaction(database) as connection:
        metadata = {"holdout_start_step": 2, "train_rows": 1, "holdout_rows": 4,
                    "train_fraud": 1, "holdout_fraud": 2}
        replace_detection_results(connection, b"model", json.dumps(metadata), [
            (1, 1.0, 100.0, None), (2, 0.8, 80.0, None), (3, 0.8, 80.0, None),
            (4, 0.2, 50.0, '[{"rule_id":"large_outbound"}]'), (5, 0.1, 10.0, None),
        ])
    return database


def test_evaluation_reports_chronological_metrics_and_queue_tie_order(scored_holdout):
    from fraudlens.detection.evaluation import evaluate_snapshot

    result = evaluate_snapshot(scored_holdout, top_ks=(1, 3, 10))
    assert result["holdout"]["step_range"] == [2, 3]
    assert result["holdout"]["fraud"] == 2
    combined = result["combined"]
    assert combined["at_cutoff"] == {"alerts": 3, "true_positives": 2, "false_positives": 1,
                                     "false_negatives": 0, "true_negatives": 1,
                                     "precision": pytest.approx(2 / 3), "recall": 1.0}
    assert combined["average_precision"] == pytest.approx(7 / 12)
    assert combined["pr_auc_trapezoidal"] == pytest.approx(2 / 3)
    assert combined["top_k"]["1"]["precision"] == 0.0
    assert combined["top_k"]["1"]["boundary_tie_size"] == 2
    assert combined["top_k"]["10"]["alerts"] == 4
    assert result["rules"]["at_cutoff"]["true_positives"] == 1
    assert result["rule_only_alerts"]["true_positives"] == 1
    assert result["by_transaction_type"]["PAYMENT"]["recall"] is None


def test_evaluation_fails_clearly_when_holdout_scores_are_incomplete(scored_holdout):
    from fraudlens.detection.evaluation import evaluate_snapshot

    with detection_transaction(scored_holdout) as connection:
        connection.execute("DELETE FROM risk_scores WHERE transaction_id = 4")
    with pytest.raises(ValueError, match="missing a stored score"):
        evaluate_snapshot(scored_holdout)
