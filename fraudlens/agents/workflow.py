"""Run the three-agent investigation workflow in-process."""

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from fraudlens.agents.openrouter import configured_report_provider
from fraudlens.agents.reporting import (
    InvestigationReport,
    ReportGenerationError,
    ReportProvider,
    generate_report,
    stub_report_provider,
)
from fraudlens.investigation.evidence import InvestigationEvidence, collect_investigation_evidence
from fraudlens.investigation.graph import GraphFindings, analyze_transaction_graph


class TransactionNotFoundError(LookupError):
    """The selected transaction does not exist."""


class InvestigationToolError(RuntimeError):
    """An evidence tool failed before reporting."""


class _InvestigationState(TypedDict):
    transaction_id: int
    evidence: NotRequired[InvestigationEvidence]
    graph: NotRequired[GraphFindings]
    report: NotRequired[InvestigationReport]


@dataclass(frozen=True)
class _RunContext:
    database_path: Path
    provider: ReportProvider


def _investigate(
    state: _InvestigationState, runtime: Runtime[_RunContext]
) -> dict[str, InvestigationEvidence]:
    transaction_id = state["transaction_id"]
    try:
        evidence = collect_investigation_evidence(runtime.context.database_path, transaction_id)
    except Exception as error:
        raise InvestigationToolError("Evidence retrieval failed") from error
    if evidence is None:
        raise TransactionNotFoundError(f"Transaction {transaction_id} was not found")
    return {"evidence": evidence}


def _analyze_graph(
    state: _InvestigationState, runtime: Runtime[_RunContext]
) -> dict[str, GraphFindings]:
    try:
        graph = analyze_transaction_graph(runtime.context.database_path, state["evidence"])
    except Exception as error:
        raise InvestigationToolError("Graph analysis failed") from error
    return {"graph": graph}


def _report(
    state: _InvestigationState, runtime: Runtime[_RunContext]
) -> dict[str, InvestigationReport]:
    return {"report": generate_report(state["evidence"], state["graph"], runtime.context.provider)}


_builder = StateGraph(_InvestigationState, context_schema=_RunContext)
_builder.add_node("investigation", _investigate)
_builder.add_node("graph_analysis", _analyze_graph)
_builder.add_node("reporting", _report)
_builder.add_edge(START, "investigation")
_builder.add_edge("investigation", "graph_analysis")
_builder.add_edge("graph_analysis", "reporting")
_builder.add_edge("reporting", END)
_workflow = _builder.compile()


def run_investigation(
    database_path: Path, transaction_id: int, *, provider: ReportProvider = stub_report_provider
) -> InvestigationReport:
    """Run retrieval, graph analysis, and reporting for one transaction."""
    # Keep transaction data out of tracing even when tracing is enabled in the shell.
    with tracing_context(enabled=False):
        result = _workflow.invoke(
            {"transaction_id": transaction_id},
            config={"recursion_limit": 4},
            context=_RunContext(database_path, provider),
        )
    return result["report"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a FraudLens investigation and generate a report.")
    parser.add_argument("database_path", type=Path)
    parser.add_argument("transaction_id", type=int)
    args = parser.parse_args()
    try:
        report = run_investigation(
            args.database_path, args.transaction_id, provider=configured_report_provider()
        )
    except (TransactionNotFoundError, InvestigationToolError, ReportGenerationError) as error:
        parser.exit(1, f"{parser.prog}: error: {error}\n")
    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
