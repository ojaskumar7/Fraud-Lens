import csv
import json
from pathlib import Path

import pytest

from fraudlens.data.paysim import PAYSIM_COLUMNS, import_paysim
from fraudlens.data.repository import detection_transaction, replace_detection_results


def _database(
    tmp_path: Path, transactions: list[tuple[int, str, str, int]]
) -> Path:
    source = tmp_path / "paysim.csv"
    with source.open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(PAYSIM_COLUMNS)
        for step, origin, destination, amount in transactions:
            writer.writerow([step, "TRANSFER", amount, origin, 0, 0, destination, 0, 0, 1, 0])
    database = tmp_path / "paysim.sqlite3"
    import_paysim(source, database)
    return database


@pytest.fixture
def neighborhood(tmp_path: Path) -> Path:
    return _database(tmp_path, [
        (3, "LATER_HOUR", "A", 1),
        (1, "B", "A", 2),
        (1, "A", "C", 3),
        (1, "C", "B", 4),
        (1, "A", "C", 5),
        (1, "C", "D", 6),
        (1, "D", "E", 7),
        (1, "C", "C", 8),
        (2, "A", "B", 0),
        (2, "A", "LATER_ROW", 9),
    ])


def test_investigation_collects_anchor_history_and_saved_risk(neighborhood):
    from fraudlens.investigation.evidence import collect_investigation_evidence

    findings = [{
        "rule_id": "zero_value_outbound",
        "transaction_id": 9,
        "evidence": {"transaction_type": "TRANSFER", "amount_cents": 0},
    }]
    with detection_transaction(neighborhood) as connection:
        replace_detection_results(connection, b"", "{}", [(9, 0.25, 50.0, json.dumps(findings))])

    evidence = collect_investigation_evidence(neighborhood, 9)

    assert evidence is not None
    assert evidence.transaction.model_dump() == {
        "id": 9, "step": 2, "transaction_type": "TRANSFER", "amount_cents": 0,
        "origin_account": "A", "destination_account": "B",
    }
    assert {
        history.account_id: [transaction.id for transaction in history.transactions]
        for history in evidence.account_histories
    } == {"A": [9, 5, 3, 2], "B": [9, 4, 2]}
    assert evidence.risk.model_dump() == {
        "transaction_id": 9, "model_score": 0.25, "risk_score": 50.0,
    }
    assert [finding.model_dump() for finding in evidence.rule_findings] == findings


def test_missing_score_keeps_rule_evidence_and_missing_transaction_returns_none(neighborhood):
    from fraudlens.investigation.evidence import collect_investigation_evidence

    evidence = collect_investigation_evidence(neighborhood, 9)

    assert evidence is not None
    assert evidence.risk is None
    assert [finding.rule_id for finding in evidence.rule_findings] == ["zero_value_outbound"]
    assert collect_investigation_evidence(neighborhood, 999) is None


def test_graph_preserves_directions_parallel_edges_and_relationship_evidence(neighborhood):
    from fraudlens.investigation.evidence import collect_investigation_evidence
    from fraudlens.investigation.graph import analyze_transaction_graph

    evidence = collect_investigation_evidence(neighborhood, 9)
    analysis = analyze_transaction_graph(neighborhood, evidence)

    assert analysis.transaction_id == 9
    assert [account.model_dump() for account in analysis.connected_accounts] == [
        {"account_id": "C", "hops": 1, "transaction_ids": [3, 4, 5]},
        {"account_id": "D", "hops": 2, "transaction_ids": [6]},
    ]
    assert [neighbor.model_dump() for neighbor in analysis.shared_neighbors] == [
        {"account_id": "C", "transaction_ids": [3, 4, 5]},
    ]
    assert [cluster.model_dump() for cluster in analysis.clusters] == [
        {"account_ids": ["A", "B", "C"], "transaction_ids": [2, 3, 4, 5, 9]},
    ]
    assert {
        item.id: (item.origin_account, item.destination_account) for item in analysis.transactions
    } == {
        2: ("B", "A"), 3: ("A", "C"), 4: ("C", "B"), 5: ("A", "C"),
        6: ("C", "D"), 8: ("C", "C"), 9: ("A", "B"),
    }
    assert analysis.truncated_accounts == []
    assert analyze_transaction_graph(neighborhood, evidence) == analysis


def test_history_and_graph_report_truncation_on_both_hops(tmp_path):
    from fraudlens.investigation.evidence import collect_investigation_evidence
    from fraudlens.investigation.graph import analyze_transaction_graph

    older = [(1, "A", f"OLD{i}", 1) for i in range(12)]
    second_hop = [(1, "C", f"NEIGHBOR{i}", 1) for i in range(12)]
    selected = [(2, "A", "C", 1), (2, "A", "B", 1)]
    database = _database(tmp_path, older + second_hop + selected)
    evidence = collect_investigation_evidence(database, 26)
    graph = analyze_transaction_graph(database, evidence)

    origin_history, destination_history = evidence.account_histories
    assert origin_history.truncated
    assert len(origin_history.transactions) == graph.history_limit == 10
    assert origin_history.transactions[0].id == 26
    assert not destination_history.truncated
    assert graph.truncated_accounts == ["A", "C"]
    assert graph.max_hops == 2
    accounts = {item.account_id: item.hops for item in graph.connected_accounts}
    assert "OLD0" not in accounts and "NEIGHBOR0" not in accounts
    assert accounts["C"] == 1 and accounts["NEIGHBOR11"] == 2


def test_self_transfer_keeps_one_anchor_and_creates_no_cluster(tmp_path):
    from fraudlens.investigation.evidence import collect_investigation_evidence
    from fraudlens.investigation.graph import analyze_transaction_graph

    database = _database(tmp_path, [(1, "A", "A", 1)])
    evidence = collect_investigation_evidence(database, 1)
    graph = analyze_transaction_graph(database, evidence)

    assert [history.account_id for history in evidence.account_histories] == ["A"]
    assert graph.connected_accounts == graph.shared_neighbors == graph.clusters == []
    assert [transaction.id for transaction in graph.transactions] == [1]
