"""PaySim heuristics that produce evidence for analyst review."""

from sqlite3 import Row
from typing import Literal

from pydantic import BaseModel


_OUTBOUND_TYPES = {"CASH_OUT", "TRANSFER"}
_LARGE_OUTBOUND_MIN_CENTS = 100_000_000
RuleId = Literal["large_outbound", "zero_value_outbound"]


class RuleFinding(BaseModel):
    rule_id: RuleId
    transaction_id: int
    evidence: dict[str, int | str]


def evaluate_rules(transaction: Row) -> list[RuleFinding]:
    """Return matched outbound heuristics for a validated PaySim row."""
    kind = transaction["transaction_type"]
    if kind not in _OUTBOUND_TYPES:
        return []

    amount = transaction["amount_cents"]
    rule_id: RuleId
    evidence: dict[str, int | str] = {"transaction_type": kind, "amount_cents": amount}
    if amount >= _LARGE_OUTBOUND_MIN_CENTS:
        rule_id = "large_outbound"
        evidence["threshold_cents"] = _LARGE_OUTBOUND_MIN_CENTS
    elif amount == 0:
        rule_id = "zero_value_outbound"
    else:
        return []

    return [
        RuleFinding(rule_id=rule_id, transaction_id=transaction["id"], evidence=evidence)
    ]
