"""FastAPI entry point for browsing and investigating scored transactions."""

import logging
import os
import sqlite3
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query
from fastapi import Path as PathParameter
from pydantic import BaseModel, Field

from fraudlens.agents.reporting import InvestigationReport, ReportGenerationError
from fraudlens.agents.workflow import (
    InvestigationToolError,
    TransactionNotFoundError,
    run_investigation,
)
from fraudlens.data.paysim import SQLITE_MAX_INTEGER
from fraudlens.data.repository import list_scored_transactions
from fraudlens.detection import REVIEW_THRESHOLD
from fraudlens.investigation.evidence import TransactionEvidence


_logger = logging.getLogger(__name__)


class SuspiciousTransaction(TransactionEvidence):
    model_score: float = Field(ge=0, le=1)
    risk_score: float = Field(ge=0, le=100)


class SuspiciousTransactionPage(BaseModel):
    transactions: list[SuspiciousTransaction]
    next_after_id: int | None


def create_app(database_path: Path | None = None) -> FastAPI:
    """Create the API for an explicit or environment-configured SQLite snapshot."""
    if database_path is None:
        database_path = Path(os.getenv("FRAUDLENS_DATABASE_PATH", "data/paysim.sqlite3"))
    database = database_path.resolve()
    application = FastAPI(
        title="FraudLens",
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
    )

    @application.get("/transactions/suspicious")
    def suspicious_transactions(
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        after_id: Annotated[int | None, Query(ge=1, le=SQLITE_MAX_INTEGER)] = None,
    ) -> SuspiciousTransactionPage:
        """List review candidates by descending risk score and transaction ID."""
        try:
            rows = list_scored_transactions(
                database, min_score=REVIEW_THRESHOLD, limit=limit + 1, after_id=after_id
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except sqlite3.Error as error:
            _logger.warning("transaction_scores_unavailable", extra={"error_type": type(error).__name__})
            raise HTTPException(503, "Transaction scores are unavailable") from error

        return SuspiciousTransactionPage(
            transactions=[SuspiciousTransaction.model_validate(dict(row)) for row in rows[:limit]],
            next_after_id=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    @application.post("/investigations/{transaction_id}")
    def investigate(
        transaction_id: Annotated[int, PathParameter(ge=1, le=SQLITE_MAX_INTEGER)],
    ) -> InvestigationReport:
        """Run the offline investigation workflow for a selected transaction."""
        try:
            return run_investigation(database, transaction_id)
        except TransactionNotFoundError as error:
            raise HTTPException(404, str(error)) from error
        except InvestigationToolError as error:
            _logger.warning("investigation_evidence_failed", extra={"transaction_id": transaction_id})
            raise HTTPException(500, "Investigation evidence could not be collected") from error
        except ReportGenerationError as error:
            _logger.warning("investigation_report_failed", extra={"transaction_id": transaction_id})
            raise HTTPException(502, "Investigation report could not be generated") from error

    return application


app = create_app()
