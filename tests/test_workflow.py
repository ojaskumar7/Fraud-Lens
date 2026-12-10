from pathlib import Path

import pytest

from fraudlens.data.paysim import import_paysim


@pytest.fixture
def database(tmp_path: Path) -> Path:
    source = tmp_path / "paysim.csv"
    source.write_text(
        "step,type,amount,nameOrig,oldbalanceOrg,newbalanceOrig,nameDest,"
        "oldbalanceDest,newbalanceDest,isFraud,isFlaggedFraud\n"
        "1,TRANSFER,2,A,0,0,C,0,0,0,0\n"
        "1,TRANSFER,3,C,0,0,B,0,0,0,0\n"
        "2,TRANSFER,0,A,0,0,B,0,0,1,0\n",
        encoding="utf-8",
    )
    path = tmp_path / "paysim.sqlite3"
    import_paysim(source, path)
    return path


def test_stub_runs_all_three_agents_and_returns_cited_report(database):
    from fraudlens.agents.workflow import run_investigation

    report = run_investigation(database, 3)

    assert report.transaction_id == 3
    assert report.generated_by == "stub"
    assert report.findings[0].evidence_id == "transaction:3"
    findings = {finding.evidence_id: finding for finding in report.findings}
    assert findings["graph:shared:C"].transaction_ids == (1, 2)
    assert findings["rule:zero_value_outbound:3"].transaction_ids == (3,)
    assert {row.id for row in report.transactions} == {1, 2, 3}
    assert all(set(action.evidence_ids) <= findings.keys() for action in report.recommended_actions)
    assert any("model score" in note for note in report.uncertainty)
    assert run_investigation(database, 3) == report


def test_report_evaluation_distinguishes_valid_reports_from_complete_evidence(database):
    from fraudlens.agents.evaluation import ReportCase, evaluate_reports

    case = ReportCase(transaction_id=3, expected_findings={
        "graph:shared:C": [1, 2], "rule:zero_value_outbound:3": [3],
    })

    def graph_only(context):
        return {"finding_ids": ["graph:shared:C"]}

    def invalid(context):
        return {"finding_ids": ["unavailable"]}

    offline = evaluate_reports(database, [case])
    partial = evaluate_reports(database, [case], provider=graph_only)
    failed = evaluate_reports(database, [case], provider=invalid)
    assert offline["valid_reports"] == 1
    assert offline["evidence_coverage"] == 1
    assert partial["valid_reports"] == 1
    assert partial["evidence_coverage"] == 0.5
    assert partial["cases"][0]["missing_findings"] == ["rule:zero_value_outbound:3"]
    assert failed["valid_reports"] == 0
    assert failed["evidence_coverage"] == 0


def test_provider_can_prioritize_validated_evidence_without_authoring_claims(database):
    from langsmith.run_helpers import get_tracing_context

    from fraudlens.agents.workflow import run_investigation

    calls = []

    def provider(context):
        calls.append(context)
        assert get_tracing_context()["enabled"] is False
        assert context.anchor.evidence_id == "transaction:3"
        assert any(item.evidence_id == "rule:zero_value_outbound:3" for item in context.candidates)
        return {"finding_ids": ["graph:shared:C"]}

    report = run_investigation(database, 3, provider=provider)

    assert len(calls) == 1
    assert [finding.evidence_id for finding in report.findings] == [
        "transaction:3", "graph:shared:C",
    ]
    assert report.generated_by == "provider"
    assert report.findings[1].statement == "Account C appears in transactions with both A and B."


@pytest.mark.parametrize(
    "draft",
    [
        {"finding_ids": ["graph:shared:invented"]},
        {"finding_ids": ["graph:shared:C", "graph:shared:C"]},
        {"finding_ids": ["transaction:3"]},
        {"finding_ids": ["graph:shared:C"], "statement": "Invented claim"},
        {"finding_ids": "graph:shared:C"},
        {"finding_ids": [1]},
        {"finding_ids": []},
        {"finding_ids": ["graph:shared:C"] * 6},
        {},
    ],
)
def test_reporting_rejects_invalid_provider_output(database, draft):
    from fraudlens.agents.reporting import ReportGenerationError
    from fraudlens.agents.workflow import run_investigation

    with pytest.raises(ReportGenerationError, match="invalid finding selection"):
        run_investigation(database, 3, provider=lambda context: draft)


def test_provider_failure_is_reported_without_retrying(database):
    from fraudlens.agents.reporting import ReportGenerationError
    from fraudlens.agents.workflow import run_investigation

    attempts = []

    def failed_provider(context):
        attempts.append(context)
        raise TimeoutError("provider details")

    with pytest.raises(ReportGenerationError, match="provider failed") as failure:
        run_investigation(database, 3, provider=failed_provider)

    assert len(attempts) == 1
    assert isinstance(failure.value.__cause__, TimeoutError)
    assert "provider details" not in str(failure.value)


def test_unknown_transaction_stops_before_reporting(database):
    from fraudlens.agents.workflow import TransactionNotFoundError, run_investigation

    with pytest.raises(TransactionNotFoundError, match="Transaction 999"):
        run_investigation(database, 999, provider=lambda context: pytest.fail("Provider called"))


def test_investigation_reports_data_failure_without_calling_provider(tmp_path):
    from fraudlens.agents.workflow import InvestigationToolError, run_investigation

    with pytest.raises(InvestigationToolError, match="Evidence retrieval failed"):
        run_investigation(
            tmp_path / "missing.sqlite3", 3, provider=lambda context: pytest.fail("Provider called")
        )


def test_graph_failure_stops_before_reporting(database, monkeypatch):
    from fraudlens.agents import workflow

    def failed_graph(database_path, evidence):
        raise RuntimeError("graph details")

    monkeypatch.setattr(workflow, "analyze_transaction_graph", failed_graph)
    with pytest.raises(workflow.InvestigationToolError, match="Graph analysis failed"):
        workflow.run_investigation(database, 3, provider=lambda context: pytest.fail("Provider called"))


def test_stub_can_report_a_single_unscored_transaction(tmp_path):
    from fraudlens.agents.workflow import run_investigation

    source = tmp_path / "paysim.csv"
    source.write_text(
        "step,type,amount,nameOrig,oldbalanceOrg,newbalanceOrig,nameDest,"
        "oldbalanceDest,newbalanceDest,isFraud,isFlaggedFraud\n"
        "1,PAYMENT,2,A,0,0,B,0,0,0,0\n",
        encoding="utf-8",
    )
    database = tmp_path / "paysim.sqlite3"
    import_paysim(source, database)

    report = run_investigation(database, 1)

    assert [item.evidence_id for item in report.findings] == ["transaction:1"]
    assert len(report.recommended_actions) == 1
    assert [row.id for row in report.transactions] == [1]
