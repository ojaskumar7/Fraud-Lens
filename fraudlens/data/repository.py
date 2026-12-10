"""Read transactions and persist detection results in SQLite."""

import json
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


@contextmanager
def read_scored_holdout(
    database_path: Path,
) -> Iterator[tuple[dict, bytes, Iterator[sqlite3.Row]]]:
    """Read the stored run and its holdout rows from one SQLite snapshot."""
    with closing(_connect_read_only(database_path)) as connection, connection:
        connection.execute("BEGIN")
        if not _has_detection_tables(connection):
            raise ValueError("The database has no detection run. Train and score it first.")
        run = connection.execute(
            "SELECT model_ubj, evaluation_json FROM detection_run WHERE id = 1"
        ).fetchone()
        if run is None:
            raise ValueError("The database has no detection run. Train and score it first.")
        metadata = json.loads(run["evaluation_json"])
        boundary = metadata.get("holdout_start_step") if isinstance(metadata, dict) else None
        if type(boundary) is not int or boundary < 1:
            raise ValueError("The detection run has no valid holdout boundary.")
        rows = connection.execute(
            """
            SELECT t.id, t.step, t.transaction_type, t.is_fraud,
                r.model_score, r.risk_score, r.rule_findings_json IS NOT NULL AS rule_hit
            FROM transactions AS t LEFT JOIN risk_scores AS r ON t.id = r.transaction_id
            WHERE t.step >= ?
            """,
            (boundary,),
        )
        yield metadata, run["model_ubj"], rows


def get_risk_score(database_path: Path, transaction_id: int) -> sqlite3.Row | None:
    """Return the current score and rule evidence for a transaction, if available."""
    with closing(_connect_read_only(database_path)) as connection:
        if not _has_detection_tables(connection):
            return None
        return connection.execute(
            "SELECT * FROM risk_scores WHERE transaction_id = ?", (transaction_id,)
        ).fetchone()


def list_scored_transactions(
    database_path: Path, *, min_score: float, limit: int, after_id: int | None = None,
    max_score: float = 100, transaction_types: tuple[str, ...] = (), min_amount_cents: int = 0,
) -> list[sqlite3.Row]:
    """Return one ranked page from the current score snapshot."""
    if limit < 1:
        raise ValueError("Score page limit must be positive")
    if min_score > max_score:
        raise ValueError("Minimum score must not exceed maximum score")

    source = "risk_scores AS r"
    if transaction_types or min_amount_cents:
        source += " JOIN transactions AS t ON t.id = r.transaction_id"
    conditions = ["r.risk_score BETWEEN :min_score AND :max_score"]
    params = {"min_score": min_score, "max_score": max_score, "limit": limit}
    if transaction_types:
        type_params = {f"type_{index}": kind for index, kind in enumerate(transaction_types)}
        placeholders = ", ".join(f":{name}" for name in type_params)
        conditions.append(f"t.transaction_type IN ({placeholders})")
        params.update(type_params)
    if min_amount_cents:
        conditions.append("t.amount_cents >= :min_amount_cents")
        params["min_amount_cents"] = min_amount_cents
    eligible = " AND ".join(conditions)

    with closing(_connect_read_only(database_path)) as connection, connection:
        connection.execute("BEGIN")
        if not _has_detection_tables(connection):
            if after_id is not None:
                raise ValueError("The page cursor is not a suspicious transaction")
            return []

        if after_id is not None:
            params["after_id"] = after_id
            cursor = connection.execute(
                f"SELECT r.risk_score FROM {source} WHERE r.transaction_id = :after_id AND {eligible}",
                params,
            ).fetchone()
            if cursor is None:
                raise ValueError("The page cursor is not a suspicious transaction")
            params["after_score"] = cursor["risk_score"]
            eligible += " AND (r.risk_score, r.transaction_id) < (:after_score, :after_id)"

        return connection.execute(
            f"""
            WITH page AS (
                SELECT r.transaction_id, r.model_score, r.risk_score
                FROM {source}
                WHERE {eligible}
                ORDER BY r.risk_score DESC, r.transaction_id DESC
                LIMIT :limit
            )
            SELECT t.id, t.step, t.transaction_type, t.amount_cents,
                t.origin_account, t.destination_account, page.model_score, page.risk_score
            FROM page JOIN transactions AS t ON t.id = page.transaction_id
            ORDER BY page.risk_score DESC, page.transaction_id DESC
            """,
            params,
        ).fetchall()
