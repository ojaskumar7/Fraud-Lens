"""Response contracts shared by the API and its dashboard client."""

from pydantic import BaseModel, Field

from fraudlens.investigation.evidence import TransactionEvidence


class SuspiciousTransaction(TransactionEvidence):
    model_score: float = Field(ge=0, le=1)
    risk_score: float = Field(ge=0, le=100)


class SuspiciousTransactionPage(BaseModel):
    transactions: list[SuspiciousTransaction]
    next_after_id: int | None
