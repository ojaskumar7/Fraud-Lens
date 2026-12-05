"""Turn grounded finding selections into structured investigation reports."""

from collections.abc import Callable, Mapping
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from fraudlens.investigation.evidence import InvestigationEvidence, TransactionEvidence
from fraudlens.investigation.graph import GraphFindings


_MAX_SUPPORTING_FINDINGS = 5


class ReportGenerationError(RuntimeError):
    """A report could not be generated from validated evidence."""


class ReportFinding(BaseModel):
    model_config = ConfigDict(frozen=True)

    evidence_id: str
    kind: Literal["transaction", "risk", "rule", "graph", "history"]
    statement: str
    transaction_ids: tuple[int, ...]


class ReportContext(BaseModel):
    model_config = ConfigDict(frozen=True)

    anchor: ReportFinding
    candidates: tuple[ReportFinding, ...]


ReportProvider = Callable[[ReportContext], Mapping[str, object]]


class _ReportSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    finding_ids: list[str] = Field(max_length=_MAX_SUPPORTING_FINDINGS)


class RecommendedAction(BaseModel):
    description: str
    evidence_ids: tuple[str, ...]


class InvestigationReport(BaseModel):
    transaction_id: int
    generated_by: Literal["stub", "provider"]
    findings: tuple[ReportFinding, ...]
    transactions: tuple[TransactionEvidence, ...]
    uncertainty: tuple[str, ...]
    recommended_actions: tuple[RecommendedAction, ...]

    @model_validator(mode="after")
    def _validate_references(self) -> Self:
        transaction_ids = {transaction.id for transaction in self.transactions}
        if any(not transaction_ids.issuperset(finding.transaction_ids) for finding in self.findings):
            raise ValueError("A finding cites a transaction absent from the report")
        evidence_ids = {finding.evidence_id for finding in self.findings}
        if any(not evidence_ids.issuperset(action.evidence_ids) for action in self.recommended_actions):
            raise ValueError("A recommended action cites a finding absent from the report")
        return self


def stub_report_provider(context: ReportContext) -> Mapping[str, object]:
    """Use the supplied evidence order to select findings without a network call."""
    return {
        "finding_ids": [
            finding.evidence_id for finding in context.candidates[:_MAX_SUPPORTING_FINDINGS]
        ]
    }


def _report_context(evidence: InvestigationEvidence, graph: GraphFindings) -> ReportContext:
    transaction = evidence.transaction
    anchor = ReportFinding(
        evidence_id=f"transaction:{transaction.id}",
        kind="transaction",
        statement=(
            f"Transaction {transaction.id} records {transaction.transaction_type} "
            f"from {transaction.origin_account} to {transaction.destination_account} "
            f"for {transaction.amount_cents:,} cents at step {transaction.step}."
        ),
        transaction_ids=(transaction.id,),
    )
    candidates = [
        ReportFinding(
            evidence_id=f"rule:{finding.rule_id}:{finding.transaction_id}",
            kind="rule",
            statement=(
                f"The {finding.rule_id.replace('_', ' ')} rule matched "
                f"transaction {finding.transaction_id}."
            ),
            transaction_ids=(finding.transaction_id,),
        )
        for finding in evidence.rule_findings
    ]
    if (risk := evidence.risk) is not None:
        candidates.append(ReportFinding(
            evidence_id=f"risk:{risk.transaction_id}",
            kind="risk",
            statement=(
                f"The stored review score for transaction {risk.transaction_id} is "
                f"{risk.risk_score:.2f} out of 100. The model output is {risk.model_score:.4f}."
            ),
            transaction_ids=(risk.transaction_id,),
        ))

    candidates.extend(
        ReportFinding(
            evidence_id=f"graph:shared:{neighbor.account_id}",
            kind="graph",
            statement=(
                f"Account {neighbor.account_id} appears in transactions with "
                f"both {transaction.origin_account} and {transaction.destination_account}."
            ),
            transaction_ids=tuple(neighbor.transaction_ids),
        )
        for neighbor in graph.shared_neighbors
    )
    candidates.extend(
        ReportFinding(
            evidence_id=f"graph:cluster:{index}",
            kind="graph",
            statement=(
                f"{', '.join(cluster.account_ids)} form a group in which each account "
                "has links to at least two other accounts in the group."
            ),
            transaction_ids=tuple(cluster.transaction_ids),
        )
        for index, cluster in enumerate(graph.clusters, start=1)
    )
    if graph.connected_accounts:
        candidates.append(ReportFinding(
            evidence_id=f"graph:connected:{transaction.id}",
            kind="graph",
            statement=(
                f"The observed graph links {len(graph.connected_accounts)} additional "
                f"accounts within {graph.max_hops} hops of the selected transaction's endpoints."
            ),
            transaction_ids=tuple(sorted({
                transaction_id
                for account in graph.connected_accounts
                for transaction_id in account.transaction_ids
            })),
        ))

    for history in evidence.account_histories:
        related_ids = tuple(item.id for item in history.transactions if item.id != transaction.id)
        if related_ids:
            candidates.append(ReportFinding(
                evidence_id=f"history:{history.account_id}",
                kind="history",
                statement=(
                    f"The sampled history contains {len(related_ids)} other "
                    f"transactions involving account {history.account_id}."
                ),
                transaction_ids=related_ids,
            ))
    return ReportContext(anchor=anchor, candidates=tuple(candidates))


def _selected_findings(context: ReportContext, provider: ReportProvider) -> tuple[ReportFinding, ...]:
    try:
        draft = provider(context)
    except Exception as error:
        raise ReportGenerationError("Report provider failed") from error

    try:
        selected = _ReportSelection.model_validate(draft).finding_ids
    except ValidationError as error:
        raise ReportGenerationError("Report provider returned an invalid finding selection") from error

    allowed = {finding.evidence_id: finding for finding in context.candidates}
    if (
        (allowed and not selected)
        or len(set(selected)) != len(selected)
        or any(evidence_id not in allowed for evidence_id in selected)
    ):
        raise ReportGenerationError("Report provider returned an invalid finding selection")
    return (context.anchor, *(allowed[evidence_id] for evidence_id in selected))


def _recommended_actions(findings: tuple[ReportFinding, ...]) -> tuple[RecommendedAction, ...]:
    actions = [RecommendedAction(
        description="Verify the selected transaction against its source record.",
        evidence_ids=(findings[0].evidence_id,),
    )]
    for kinds, description in (
        ({"risk", "rule"}, "Review the cited model or rule signals with the transaction details."),
        ({"graph", "history"}, "Review the cited related transactions for additional context."),
    ):
        ids = tuple(finding.evidence_id for finding in findings if finding.kind in kinds)
        if ids:
            actions.append(RecommendedAction(description=description, evidence_ids=ids))
    return tuple(actions)


def generate_report(
    evidence: InvestigationEvidence, graph: GraphFindings, provider: ReportProvider
) -> InvestigationReport:
    findings = _selected_findings(_report_context(evidence, graph), provider)
    records = {record.id: record for record in graph.transactions}
    records[evidence.transaction.id] = evidence.transaction
    cited_ids = {transaction_id for finding in findings for transaction_id in finding.transaction_ids}
    if not cited_ids <= records.keys():
        raise ReportGenerationError("A selected finding has unavailable transaction evidence")

    uncertainty = [
        "The observed patterns require analyst verification.",
        f"Relationships describe a sampled neighborhood of up to {graph.max_hops} hops, "
        f"with at most {graph.history_limit} transactions per queried account.",
    ]
    if graph.truncated_accounts:
        uncertainty.append(
            f"The history limit was reached for {len(graph.truncated_accounts)} accounts."
        )
    if evidence.risk is None:
        uncertainty.append("A stored model score was unavailable for the selected transaction.")
    else:
        uncertainty.append("The stored risk score is an uncalibrated indicator for review.")

    return InvestigationReport(
        transaction_id=evidence.transaction.id,
        generated_by="stub" if provider is stub_report_provider else "provider",
        findings=findings,
        transactions=tuple(records[transaction_id] for transaction_id in sorted(cited_ids)),
        uncertainty=tuple(uncertainty),
        recommended_actions=_recommended_actions(findings),
    )
