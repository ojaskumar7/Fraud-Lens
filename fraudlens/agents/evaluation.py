"""Benchmark investigation reports against a case manifest of expected citations."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Annotated

from pydantic import BaseModel, Field, TypeAdapter

from fraudlens.agents.openrouter import configured_report_provider
from fraudlens.agents.reporting import ReportGenerationError, ReportProvider, stub_report_provider
from fraudlens.agents.workflow import InvestigationToolError, TransactionNotFoundError, run_investigation


CitationIds = Annotated[tuple[int, ...], Field(min_length=1)]


class ReportCase(BaseModel):
    transaction_id: int = Field(ge=1)
    expected_findings: dict[str, CitationIds] = Field(min_length=1)


def evaluate_reports(
    database_path: Path, cases: list[ReportCase], *, provider: ReportProvider = stub_report_provider
) -> dict:
    """Measure validity and whether each expected finding cites all its source records."""
    if not cases:
        raise ValueError("Provide at least one investigation case.")

    results = []
    for case in cases:
        start = perf_counter()
        findings: dict[str, tuple[int, ...]] = {}
        error = None
        try:
            report = run_investigation(database_path, case.transaction_id, provider=provider)
            anchor = next((row for row in report.transactions if row.id == case.transaction_id), None)
            if anchor is None:
                raise ReportGenerationError("The report is missing the anchor transaction.")
            if any((row.step, row.id) > (anchor.step, anchor.id) for row in report.transactions):
                raise ReportGenerationError("The report cites future evidence.")
            findings = {finding.evidence_id: finding.transaction_ids for finding in report.findings}
        except (ReportGenerationError, InvestigationToolError, TransactionNotFoundError) as failure:
            error = str(failure)

        expected = case.expected_findings
        missing = [key for key, ids in expected.items() if not set(ids).issubset(findings.get(key, ()))]
        results.append({
            "transaction_id": case.transaction_id, "valid_report": error is None,
            "error": error, "expected_findings": len(expected),
            "covered_findings": len(expected) - len(missing), "missing_findings": missing,
            "elapsed_ms": (perf_counter() - start) * 1000,
        })
    return {
        "valid_reports": sum(item["valid_report"] for item in results),
        "reports_attempted": len(results),
        "evidence_coverage": (
            sum(item["covered_findings"] for item in results) / sum(item["expected_findings"] for item in results)
        ),
        "median_elapsed_ms": median(item["elapsed_ms"] for item in results),
        "cases": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database_path", type=Path)
    parser.add_argument("cases", type=Path)
    parser.add_argument("--include-live", action="store_true", help="Also evaluate the configured OpenRouter model.")
    args = parser.parse_args()
    try:
        manifest = args.cases.read_bytes()
        cases = TypeAdapter(list[ReportCase]).validate_json(manifest)
        result = {"case_manifest_sha256": hashlib.sha256(manifest).hexdigest()}
        if args.include_live:
            model = os.getenv("OPENROUTER_MODEL", "").strip()
            provider = configured_report_provider()
            if provider is stub_report_provider or not model:
                raise ValueError("Live evaluation requires OPENROUTER_API_KEY and an explicit OPENROUTER_MODEL.")
            result["live"] = {"model": model, **evaluate_reports(args.database_path, cases, provider=provider)}
        result["offline"] = evaluate_reports(args.database_path, cases)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: error: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
