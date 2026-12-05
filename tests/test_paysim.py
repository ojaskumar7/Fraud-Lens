import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest


HEADER = (
    "step,type,amount,nameOrig,oldbalanceOrg,newbalanceOrig,nameDest,"
    "oldbalanceDest,newbalanceDest,isFraud,isFlaggedFraud\n"
)
PAYMENT = "2,PAYMENT,12.34,C1,50,37.66,M2,0,0,0,0\n"
TRANSFER = "1,TRANSFER,1.2E2,C3,120,0,C1,120,240,1,1\n"


@pytest.fixture
def paths(tmp_path: Path) -> tuple[Path, Path]:
    return tmp_path / "paysim.csv", tmp_path / "paysim.sqlite3"


def run_import(source: Path, database: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "fraudlens.data.paysim", str(source), str(database)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_imports_transactions_for_lookup(paths):
    from fraudlens.data.repository import get_transaction

    source, database = paths
    source.write_text(HEADER + PAYMENT + TRANSFER, encoding="utf-8")

    result = run_import(source, database)

    assert result.returncode == 0, result.stderr
    assert "Imported 2 transactions" in result.stdout
    assert dict(get_transaction(database, 2)) == {
        "id": 2,
        "step": 1,
        "transaction_type": "TRANSFER",
        "amount_cents": 12_000,
        "origin_account": "C3",
        "origin_old_balance_cents": 12_000,
        "origin_new_balance_cents": 0,
        "destination_account": "C1",
        "destination_old_balance_cents": 12_000,
        "destination_new_balance_cents": 24_000,
        "is_fraud": 1,
        "is_flagged_fraud": 1,
    }
    assert get_transaction(database, 3) is None


def test_account_history_includes_both_directions_in_step_order(paths):
    from fraudlens.data.paysim import import_paysim
    from fraudlens.data.repository import get_account_history

    source, database = paths
    self_transfer = "1,TRANSFER,1,C1,100,99,C1,99,100,0,0\n"
    source.write_text(HEADER + PAYMENT + TRANSFER + self_transfer, encoding="utf-8")
    import_paysim(source, database)

    assert [row["id"] for row in get_account_history(database, "C1")] == [2, 3, 1]
    assert [row["id"] for row in get_account_history(database, "M2")] == [1]
    assert get_account_history(database, "unknown") == []


@pytest.mark.parametrize(
    "invalid_row",
    [
        PAYMENT.replace("12.34", "NaN"),
        PAYMENT.replace("12.34", "1.001"),
        PAYMENT.replace("12.34", "-1.00"),
        PAYMENT.replace("12.34", "92233720368547758.08"),
        PAYMENT.replace("2,PAYMENT", "0,PAYMENT"),
        PAYMENT.replace("PAYMENT", "UNKNOWN"),
        PAYMENT.replace(",C1,", ",,"),
        PAYMENT.removesuffix(",0\n") + ",2\n",
        PAYMENT.removesuffix(",0\n") + "\n",
        PAYMENT.rstrip("\n") + ",extra\n",
    ],
)
def test_invalid_row_rolls_back_import_and_allows_retry(paths, invalid_row):
    from fraudlens.data.paysim import import_paysim

    source, database = paths
    source.write_text(HEADER + PAYMENT + invalid_row, encoding="utf-8")

    with pytest.raises(ValueError, match="line 3"):
        import_paysim(source, database)

    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT name FROM sqlite_schema").fetchall() == []

    source.write_text(HEADER + PAYMENT, encoding="utf-8")
    assert import_paysim(source, database) == 1


@pytest.mark.parametrize("content", ["", "step,type\n", HEADER, HEADER + "\n"])
def test_cli_rejects_missing_schema_or_empty_data(paths, content):
    source, database = paths
    source.write_text(content, encoding="utf-8")

    result = run_import(source, database)

    assert result.returncode != 0
    assert "error:" in result.stderr
    assert "Traceback" not in result.stderr


def test_reimport_preserves_existing_transactions(paths):
    from fraudlens.data.paysim import import_paysim
    from fraudlens.data.repository import get_transaction

    source, database = paths
    source.write_text(HEADER + PAYMENT, encoding="utf-8")
    import_paysim(source, database)
    source.write_text(HEADER + TRANSFER, encoding="utf-8")

    result = run_import(source, database)

    assert result.returncode != 0
    assert "already exists" in result.stderr
    assert get_transaction(database, 1)["amount_cents"] == 1234


@pytest.mark.skipif(sys.platform == "win32", reason="Windows reserves colons in filenames")
@pytest.mark.parametrize("filename", [":memory:", "file::memory:?cache=shared"])
def test_sqlite_connection_names_are_literal_output_paths(paths, monkeypatch, filename):
    from fraudlens.data.paysim import import_paysim
    from fraudlens.data.repository import get_transaction

    source, _ = paths
    monkeypatch.chdir(source.parent)
    database = Path(filename)
    source.write_text(HEADER + PAYMENT, encoding="utf-8")

    assert import_paysim(source, database) == 1
    assert get_transaction(database, 1)["amount_cents"] == 1234


def test_reading_a_missing_database_does_not_create_a_file(paths):
    from fraudlens.data.repository import get_transaction

    _, database = paths
    with pytest.raises(sqlite3.OperationalError):
        get_transaction(database, 1)
    assert not database.exists()
