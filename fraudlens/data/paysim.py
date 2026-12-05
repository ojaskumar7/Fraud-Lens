"""Import a PaySim CSV with `python -m fraudlens.data.paysim`."""

import argparse
import csv
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from decimal import Context, Decimal, DecimalException, Inexact, InvalidOperation
from operator import itemgetter
from pathlib import Path
from typing import TextIO


PAYSIM_COLUMNS = (
    "step", "type", "amount", "nameOrig", "oldbalanceOrg", "newbalanceOrig",
    "nameDest", "oldbalanceDest", "newbalanceDest", "isFraud", "isFlaggedFraud",
)
TRANSACTION_TYPES = {"CASH_IN", "CASH_OUT", "DEBIT", "PAYMENT", "TRANSFER"}
CENT = Decimal("0.01")
SQLITE_MAX_INTEGER = 2**63 - 1

CREATE_TRANSACTIONS = """
CREATE TABLE transactions (
    id INTEGER PRIMARY KEY,
    step INTEGER NOT NULL,
    transaction_type TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    origin_account TEXT NOT NULL,
    origin_old_balance_cents INTEGER NOT NULL,
    origin_new_balance_cents INTEGER NOT NULL,
    destination_account TEXT NOT NULL,
    destination_old_balance_cents INTEGER NOT NULL,
    destination_new_balance_cents INTEGER NOT NULL,
    is_fraud INTEGER NOT NULL,
    is_flagged_fraud INTEGER NOT NULL
)
"""

INSERT_TRANSACTION = """
INSERT INTO transactions (
    step, transaction_type, amount_cents, origin_account, origin_old_balance_cents,
    origin_new_balance_cents, destination_account, destination_old_balance_cents,
    destination_new_balance_cents, is_fraud, is_flagged_fraud
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


def _cents(value: str, context: Context) -> int:
    try:
        amount = Decimal(value, context=context)
        if not amount.is_finite() or amount < 0:
            raise ValueError("amounts and balances must be finite and nonnegative")
        cents = int(context.scaleb(context.quantize(amount, CENT), 2))
    except DecimalException as error:
        raise ValueError("amounts and balances must fit in whole cents") from error
    if cents > SQLITE_MAX_INTEGER:
        raise ValueError("amount or balance exceeds SQLite integer range")
    return cents


def _transaction_rows(source: TextIO) -> Iterator[tuple[int | str, ...]]:
    reader = csv.reader(source, strict=True)
    money_context = Context(prec=19, traps=[Inexact, InvalidOperation])
    try:
        header = next(reader, [])
        if sorted(header) != sorted(PAYSIM_COLUMNS):
            raise ValueError("CSV header must contain the PaySim columns exactly once")
        order_columns = itemgetter(*(header.index(column) for column in PAYSIM_COLUMNS))

        for row in reader:
            if not row:
                continue
            try:
                if len(row) != len(PAYSIM_COLUMNS):
                    raise ValueError("wrong number of columns")
                (
                    step, kind, amount, origin, origin_old, origin_new, destination,
                    destination_old, destination_new, fraud, flagged,
                ) = order_columns(row)
                if not step.isascii() or not step.isdecimal():
                    raise ValueError("step must be a positive SQLite integer")
                step_number = int(step)
                if not 1 <= step_number <= SQLITE_MAX_INTEGER:
                    raise ValueError("step must be a positive SQLite integer")
                if kind not in TRANSACTION_TYPES:
                    raise ValueError("unknown transaction type")
                if not origin.strip() or not destination.strip():
                    raise ValueError("account IDs must be nonempty")
                if fraud not in {"0", "1"} or flagged not in {"0", "1"}:
                    raise ValueError("fraud labels must be 0 or 1")

                yield (
                    step_number, kind, _cents(amount, money_context), origin,
                    _cents(origin_old, money_context), _cents(origin_new, money_context),
                    destination, _cents(destination_old, money_context),
                    _cents(destination_new, money_context), int(fraud), int(flagged),
                )
            except ValueError as error:
                raise ValueError(f"CSV line {reader.line_num}: {error}") from error
    except csv.Error as error:
        raise ValueError(f"CSV line {reader.line_num}: {error}") from error


def import_paysim(csv_path: Path, database_path: Path) -> int:
    """Import all rows atomically into a database without a transactions table."""
    with (
        csv_path.open(encoding="utf-8-sig", newline="") as source,
        closing(sqlite3.connect(database_path.resolve())) as connection,
        connection,
    ):
        # Start before DDL so the table and indexes roll back along with the rows.
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(CREATE_TRANSACTIONS)
        count = connection.executemany(INSERT_TRANSACTION, _transaction_rows(source)).rowcount
        if count == 0:
            raise ValueError("CSV has no transactions")
        connection.execute("CREATE INDEX transactions_origin ON transactions (origin_account)")
        connection.execute(
            "CREATE INDEX transactions_destination ON transactions (destination_account)"
        )
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Import a PaySim CSV into SQLite.")
    parser.add_argument("csv_path", type=Path)
    parser.add_argument("database_path", type=Path)
    args = parser.parse_args()
    try:
        count = import_paysim(args.csv_path, args.database_path)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"{parser.prog}: error: {error}\n")
    print(f"Imported {count:,} transactions into {args.database_path}")


if __name__ == "__main__":
    main()
