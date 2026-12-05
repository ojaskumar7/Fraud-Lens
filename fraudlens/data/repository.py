"""Read transactions and persist detection results in SQLite."""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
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


def get_recent_account_history(
    database_path: Path, account_id: str, *, through: tuple[int, int], limit: int
) -> list[sqlite3.Row]:
    """Return at most limit incident transactions, newest first, through (step, id)."""
    if limit < 1:
        raise ValueError("History limit must be positive")
    with closing(_connect_read_only(database_path)) as connection:
        return connection.execute(
            """
            SELECT id, step, transaction_type, amount_cents, origin_account, destination_account
            FROM transactions
            WHERE (origin_account = ? OR destination_account = ?) AND (step, id) <= (?, ?)
            ORDER BY step DESC, id DESC
            LIMIT ?
            """,
            (account_id, account_id, *through, limit),
        ).fetchall()


@contextmanager
def detection_transaction(database_path: Path) -> Iterator[sqlite3.Connection]:
    """Hold one transaction across training reads and score replacement."""
    uri = f"{database_path.resolve().as_uri()}?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        yield connection


def transaction_step_counts(connection: sqlite3.Connection) -> list[tuple[int, int]]:
    rows = connection.execute(
        "SELECT step, count(*) AS row_count FROM transactions GROUP BY step ORDER BY step"
    )
    return [(row["step"], row["row_count"]) for row in rows]


def iter_model_rows(connection: sqlite3.Connection) -> Iterator[sqlite3.Row]:
    yield from connection.execute(
        "SELECT id, transaction_type, amount_cents, is_fraud "
        "FROM transactions ORDER BY step, id"
    )


def replace_detection_results(
    connection: sqlite3.Connection,
    model_ubj: bytes,
    evaluation_json: str,
    scores: Iterable[tuple[int, float, float, str | None]],
) -> None:
    """Replace the current model, evaluation and scores inside the caller's transaction."""
    connection.execute("""
        CREATE TABLE IF NOT EXISTS detection_run (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            model_ubj BLOB NOT NULL,
            evaluation_json TEXT NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS risk_scores (
            transaction_id INTEGER PRIMARY KEY REFERENCES transactions(id),
            model_score REAL NOT NULL CHECK (model_score BETWEEN 0 AND 1),
            risk_score REAL NOT NULL CHECK (risk_score BETWEEN 0 AND 100),
            rule_findings_json TEXT
        )
    """)
    connection.execute("DELETE FROM risk_scores")
    connection.executemany(
        "INSERT INTO risk_scores (transaction_id, model_score, risk_score, rule_findings_json) "
        "VALUES (?, ?, ?, ?)",
        scores,
    )
    connection.execute(
        """
        INSERT INTO detection_run (id, model_ubj, evaluation_json) VALUES (1, ?, ?)
        ON CONFLICT (id) DO UPDATE SET
            model_ubj = excluded.model_ubj,
            evaluation_json = excluded.evaluation_json
        """,
        (model_ubj, evaluation_json),
    )


def _has_detection_tables(connection: sqlite3.Connection) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'detection_run'"
    ).fetchone() is not None


def get_detection_run(database_path: Path) -> sqlite3.Row | None:
    """Return the current trained model and evaluation, if available."""
    with closing(_connect_read_only(database_path)) as connection:
        if not _has_detection_tables(connection):
            return None
        return connection.execute(
            "SELECT model_ubj, evaluation_json FROM detection_run WHERE id = 1"
        ).fetchone()


def get_risk_score(database_path: Path, transaction_id: int) -> sqlite3.Row | None:
    """Return the current score and rule evidence for a transaction, if available."""
    with closing(_connect_read_only(database_path)) as connection:
        if not _has_detection_tables(connection):
            return None
        return connection.execute(
            "SELECT * FROM risk_scores WHERE transaction_id = ?", (transaction_id,)
        ).fetchone()


def list_scored_transactions(
    database_path: Path, *, min_score: float, limit: int, after_id: int | None = None
) -> list[sqlite3.Row]:
    """Return one ranked page from the current score snapshot."""
    if limit < 1:
        raise ValueError("Score page limit must be positive")
    with closing(_connect_read_only(database_path)) as connection, connection:
        connection.execute("BEGIN")
        if not _has_detection_tables(connection):
            if after_id is not None:
                raise ValueError("The page cursor is not a suspicious transaction")
            return []

        after_score = None
        if after_id is not None:
            cursor = connection.execute(
                "SELECT risk_score FROM risk_scores WHERE transaction_id = ? AND risk_score >= ?",
                (after_id, min_score),
            ).fetchone()
            if cursor is None:
                raise ValueError("The page cursor is not a suspicious transaction")
            after_score = cursor["risk_score"]

        return connection.execute(
            """
            WITH page AS (
                SELECT transaction_id, model_score, risk_score
                FROM risk_scores
                WHERE risk_score >= :min_score
                    AND (:after_id IS NULL OR (risk_score, transaction_id) < (:after_score, :after_id))
                ORDER BY risk_score DESC, transaction_id DESC
                LIMIT :limit
            )
            SELECT t.id, t.step, t.transaction_type, t.amount_cents,
                t.origin_account, t.destination_account, page.model_score, page.risk_score
            FROM page JOIN transactions AS t ON t.id = page.transaction_id
            ORDER BY page.risk_score DESC, page.transaction_id DESC
            """,
            {"min_score": min_score, "after_id": after_id, "after_score": after_score, "limit": limit},
        ).fetchall()
