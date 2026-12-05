"""Read transactions from the local SQLite database."""

import sqlite3
from contextlib import closing
from pathlib import Path


def _connect_read_only(database_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"{database_path.resolve().as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def get_transaction(database_path: Path, transaction_id: int) -> sqlite3.Row | None:
    """Return a transaction by its local ID, or None if the ID is absent."""
    with closing(_connect_read_only(database_path)) as connection:
        return connection.execute(
            "SELECT * FROM transactions WHERE id = ?", (transaction_id,)
        ).fetchone()


def get_account_history(database_path: Path, account_id: str) -> list[sqlite3.Row]:
    """Return incoming and outgoing transactions in step and ID order."""
    with closing(_connect_read_only(database_path)) as connection:
        return connection.execute(
            """
            SELECT * FROM transactions
            WHERE origin_account = ? OR destination_account = ?
            ORDER BY step, id
            """,
            (account_id, account_id),
        ).fetchall()
