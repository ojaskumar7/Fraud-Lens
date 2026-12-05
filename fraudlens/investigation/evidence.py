"""Retrieve evidence for a selected transaction."""

from pathlib import Path

from pydantic import BaseModel, Field, TypeAdapter

from fraudlens.data.repository import (
    get_recent_account_history,
    get_risk_score,
    get_transaction,
)
from fraudlens.detection.rules import RuleFinding, evaluate_rules


HISTORY_LIMIT = 10
_RULE_FINDINGS = TypeAdapter(list[RuleFinding])


class TransactionEvidence(BaseModel):
    id: int
    step: int
    transaction_type: str
    amount_cents: int
    origin_account: str
    destination_account: str


class AccountHistory(BaseModel):
    account_id: str
    transactions: list[TransactionEvidence]
    truncated: bool


class RiskEvidence(BaseModel):
    transaction_id: int
    model_score: float = Field(ge=0, le=1)
    risk_score: float = Field(ge=0, le=100)


class InvestigationEvidence(BaseModel):
    transaction: TransactionEvidence
    account_histories: list[AccountHistory]
    risk: RiskEvidence | None
    rule_findings: list[RuleFinding]


def collect_account_history(
    database_path: Path, account_id: str, through: TransactionEvidence
) -> AccountHistory:
    rows = get_recent_account_history(
        database_path,
        account_id,
        through=(through.step, through.id),
        limit=HISTORY_LIMIT + 1,
    )
    return AccountHistory(
        account_id=account_id,
        transactions=[
            TransactionEvidence.model_validate(dict(row)) for row in rows[:HISTORY_LIMIT]
        ],
        truncated=len(rows) > HISTORY_LIMIT,
    )


def collect_investigation_evidence(
    database_path: Path, transaction_id: int
) -> InvestigationEvidence | None:
    """Return transaction, bounded histories, and score evidence if the ID exists."""
    row = get_transaction(database_path, transaction_id)
    if row is None:
        return None

    transaction = TransactionEvidence.model_validate(dict(row))
    accounts = dict.fromkeys((transaction.origin_account, transaction.destination_account))
    histories = [
        collect_account_history(database_path, account, transaction) for account in accounts
    ]
    score = get_risk_score(database_path, transaction_id)
    if score is None:
        risk = None
        findings = evaluate_rules(row)
    else:
        risk = RiskEvidence.model_validate(dict(score))
        saved_findings = score["rule_findings_json"]
        findings = _RULE_FINDINGS.validate_json(saved_findings) if saved_findings is not None else []

    return InvestigationEvidence(
        transaction=transaction,
        account_histories=histories,
        risk=risk,
        rule_findings=findings,
    )
