import csv
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from fraudlens.data.paysim import import_paysim
from fraudlens.data.repository import get_transaction


@pytest.fixture
def transaction(tmp_path: Path) -> Callable[..., sqlite3.Row]:
    def load_transaction(**overrides: int | str) -> sqlite3.Row:
        values = {
            "step": 1,
            "type": "CASH_OUT",
            "amount": "1000000.00",
            "nameOrig": "C1",
            "oldbalanceOrg": 850,
            "newbalanceOrig": 0,
            "nameDest": "C2",
            "oldbalanceDest": 120,
            "newbalanceDest": 970,
            "isFraud": 0,
            "isFlaggedFraud": 0,
        }
        values.update(overrides)
        source = tmp_path / "paysim.csv"
        with source.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=list(values))
            writer.writeheader()
            writer.writerow(values)
        database = tmp_path / "paysim.sqlite3"
        import_paysim(source, database)
        row = get_transaction(database, 1)
        assert row is not None
        return row

    return load_transaction


@pytest.mark.parametrize(
    ("kind", "indicators"),
    [
        ("CASH_IN", (1, 0, 0, 0, 0)),
        ("CASH_OUT", (0, 1, 0, 0, 0)),
        ("DEBIT", (0, 0, 1, 0, 0)),
        ("PAYMENT", (0, 0, 0, 1, 0)),
        ("TRANSFER", (0, 0, 0, 0, 1)),
    ],
)
def test_preprocessing_encodes_exact_amount_and_every_type(transaction, kind, indicators):
    from fraudlens.detection.preprocessing import FEATURE_NAMES, transaction_features

    assert FEATURE_NAMES == (
        "amount_cents", "type_cash_in", "type_cash_out", "type_debit",
        "type_payment", "type_transfer",
    )
    row = transaction(type=kind, amount="12.34")
    assert transaction_features(row) == (1234, *indicators)


def test_preprocessing_reads_only_inference_fields():
    from fraudlens.detection.preprocessing import transaction_features

    with closing(sqlite3.connect(":memory:")) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT 1234 AS amount_cents, 'TRANSFER' AS transaction_type"
        ).fetchone()

    assert transaction_features(row) == (1234, 0, 0, 0, 0, 1)


def test_preprocessing_rejects_unknown_types():
    from fraudlens.detection.preprocessing import transaction_features

    with closing(sqlite3.connect(":memory:")) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT 1234 AS amount_cents, 'UNKNOWN' AS transaction_type"
        ).fetchone()

    with pytest.raises(ValueError, match="transaction type"):
        transaction_features(row)


@pytest.mark.parametrize(
    ("kind", "amount", "amount_cents"),
    [
        ("CASH_OUT", "1000000.00", 100_000_000),
        ("TRANSFER", "1000000.00", 100_000_000),
        ("TRANSFER", "1000000.01", 100_000_001),
    ],
)
def test_large_outbound_rule_includes_threshold_and_evidence(
    transaction, kind, amount, amount_cents
):
    from fraudlens.detection.rules import evaluate_rules

    finding, = evaluate_rules(transaction(type=kind, amount=amount))
    assert finding.model_dump() == {
        "rule_id": "large_outbound",
        "transaction_id": 1,
        "evidence": {
            "transaction_type": kind,
            "amount_cents": amount_cents,
            "threshold_cents": 100_000_000,
        },
    }


@pytest.mark.parametrize("kind", ["CASH_OUT", "TRANSFER"])
def test_zero_value_outbound_rule_includes_evidence(transaction, kind):
    from fraudlens.detection.rules import evaluate_rules

    finding, = evaluate_rules(transaction(type=kind, amount=0))
    assert finding.model_dump() == {
        "rule_id": "zero_value_outbound",
        "transaction_id": 1,
        "evidence": {"transaction_type": kind, "amount_cents": 0},
    }


@pytest.mark.parametrize(
    ("kind", "amount"),
    [
        ("CASH_OUT", "999999.99"),
        ("TRANSFER", "0.01"),
        ("CASH_IN", "1000000.00"),
        ("PAYMENT", "1000000.00"),
        ("DEBIT", "1000000.00"),
        ("PAYMENT", "0.00"),
    ],
)
def test_rules_ignore_non_matches_even_with_fraud_labels(transaction, kind, amount):
    from fraudlens.detection.rules import evaluate_rules

    row = transaction(type=kind, amount=amount, isFraud=1, isFlaggedFraud=1)
    assert evaluate_rules(row) == []
