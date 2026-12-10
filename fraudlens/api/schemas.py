"""Queue and response contracts shared by the API and its dashboard client."""

from pydantic import BaseModel, Field, field_validator

from fraudlens.data.paysim import SQLITE_MAX_INTEGER, TRANSACTION_TYPES
from fraudlens.detection import REVIEW_THRESHOLD
from fraudlens.investigation.evidence import TransactionEvidence


class QueueFilters(BaseModel):
    min_score: float = Field(default=REVIEW_THRESHOLD, ge=0, le=100)
    max_score: float = Field(default=100, ge=0, le=100)
    transaction_types: tuple[str, ...] = Field(default=(), max_length=len(TRANSACTION_TYPES))
    min_amount_cents: int = Field(default=0, ge=0, le=SQLITE_MAX_INTEGER)

    @field_validator("transaction_types")
    @classmethod
    def supported_types(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if not TRANSACTION_TYPES.issuperset(values):
            raise ValueError("Unknown PaySim transaction type")
        return values


class QueueQuery(QueueFilters):
    limit: int = Field(default=25, ge=1, le=100)
    after_id: int | None = Field(default=None, ge=1, le=SQLITE_MAX_INTEGER)


class SuspiciousTransaction(TransactionEvidence):
    model_score: float = Field(ge=0, le=1)
    risk_score: float = Field(ge=0, le=100)


class SuspiciousTransactionPage(BaseModel):
    transactions: list[SuspiciousTransaction]
    next_after_id: int | None
