import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from fraudlens.data.paysim import import_paysim
from fraudlens.data.repository import detection_transaction, replace_detection_results


@pytest.fixture
def database(tmp_path: Path) -> Path:
    source = tmp_path / "paysim.csv"
    source.write_text(
        "step,type,amount,nameOrig,oldbalanceOrg,newbalanceOrig,nameDest,"
        "oldbalanceDest,newbalanceDest,isFraud,isFlaggedFraud\n"
        "1,TRANSFER,20,A,0,0,B,0,0,0,0\n"
        "2,CASH_OUT,30,A,0,0,C,0,0,1,1\n"
        "2,TRANSFER,40,C,0,0,B,0,0,1,0\n"
        "3,PAYMENT,50,A,0,0,B,0,0,0,0\n"
        "3,PAYMENT,60,A,0,0,B,0,0,0,0\n"
        "4,TRANSFER,70,B,0,0,C,0,0,0,0\n",
        encoding="utf-8",
    )
    path = tmp_path / "paysim.sqlite3"
    import_paysim(source, path)
    return path


@pytest.fixture
def scored_database(database: Path) -> Path:
    with detection_transaction(database) as connection:
        replace_detection_results(connection, b"", "{}", [
            (1, 0.54, 54.0, None),
            (2, 0.90, 90.0, None),
            (3, 0.90, 90.0, None),
            (4, 0.49, 49.0, None),
            (6, 0.50, 50.0, None),
        ])
    return database


@pytest.fixture
def client(scored_database, monkeypatch):
    from fraudlens.api.app import create_app

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with TestClient(create_app(scored_database)) as client:
        yield client


def test_suspicious_list_pages_through_ties_and_includes_threshold(client):
    page = client.get("/transactions/suspicious", params={"limit": 1})
    assert page.status_code == 200
    payload = page.json()
    assert payload["transactions"] == [{
        "id": 3, "step": 2, "transaction_type": "TRANSFER", "amount_cents": 4000,
        "origin_account": "C", "destination_account": "B",
        "model_score": 0.90, "risk_score": 90.0,
    }]
    assert payload["next_after_id"] == 3

    page = client.get("/transactions/suspicious", params={"limit": 2, "after_id": 3})
    assert page.status_code == 200
    assert [item["id"] for item in page.json()["transactions"]] == [2, 1]
    assert page.json()["next_after_id"] == 1

    page = client.get("/transactions/suspicious", params={"limit": 2, "after_id": 1})
    assert page.status_code == 200
    assert [item["id"] for item in page.json()["transactions"]] == [6]
    assert page.json()["next_after_id"] is None


def test_queue_combines_filters_before_paging_and_rejects_an_excluded_cursor(client):
    params = {"min_score": 49, "max_score": 55, "transaction_types": ["PAYMENT", "TRANSFER"],
              "min_amount_cents": 3000, "limit": 1}
    page = client.get("/transactions/suspicious", params=params)
    assert page.status_code == 200
    assert [item["id"] for item in page.json()["transactions"]] == [6]
    assert page.json()["next_after_id"] == 6

    page = client.get("/transactions/suspicious", params={**params, "after_id": 6})
    assert [item["id"] for item in page.json()["transactions"]] == [4]
    assert page.json()["next_after_id"] is None
    assert client.get("/transactions/suspicious", params={**params, "after_id": 1}).status_code == 422

    transfers = client.get("/transactions/suspicious", params={"transaction_types": "TRANSFER"})
    assert [item["id"] for item in transfers.json()["transactions"]] == [3, 1, 6]


def test_queue_rejects_reversed_score_range_and_unknown_type(client):
    assert client.get("/transactions/suspicious", params={"min_score": 90, "max_score": 80}).status_code == 422
    assert client.get("/transactions/suspicious", params={"transaction_types": "INVALID"}).status_code == 422


def test_listing_before_scoring_returns_an_empty_page(database, monkeypatch):
    from fraudlens.api.app import create_app

    monkeypatch.setenv("FRAUDLENS_DATABASE_PATH", str(database))
    with TestClient(create_app()) as client:
        page = client.get("/transactions/suspicious")

    assert page.status_code == 200
    assert page.json() == {"transactions": [], "next_after_id": None}


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"after_id": -1},
        {"after_id": 2**63},
        {"after_id": 4},
        {"after_id": 5},
        {"after_id": 999},
    ],
)
def test_listing_rejects_invalid_page_parameters(client, params):
    assert client.get("/transactions/suspicious", params=params).status_code == 422


def test_investigation_returns_the_existing_grounded_stub_report(client):
    response = client.post("/investigations/3")

    assert response.status_code == 200
    report = response.json()
    assert report["transaction_id"] == 3
    assert report["generated_by"] == "stub"
    assert report["findings"][0]["evidence_id"] == "transaction:3"
    assert any(finding["evidence_id"] == "risk:3" for finding in report["findings"])
    assert {record["id"] for record in report["transactions"]} == {1, 2, 3}
    assert report["recommended_actions"]


@pytest.mark.parametrize(
    "model, finding_id, expected_status",
    [(None, "risk:3", 200), ("deepseek/deepseek-v4.1-flash-1017", "risk:3", 200), (None, "invented", 502)],
)
def test_investigation_uses_openrouter_and_validates_its_selection(
    scored_database, monkeypatch, model, finding_id, expected_status
):
    from fraudlens.api.app import create_app

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    if model is None:
        monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    else:
        monkeypatch.setenv("OPENROUTER_MODEL", model)
    calls = []

    def complete(url, *, headers, json, timeout):
        calls.append(json)
        assert url == "https://openrouter.ai/api/v1/chat/completions"
        assert headers["Authorization"] == "Bearer test-key"
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": f'{{"finding_ids":["{finding_id}"]}}'}}]},
        )

    monkeypatch.setattr(httpx, "post", complete)
    with TestClient(create_app(scored_database)) as client:
        response = client.post("/investigations/3")

    assert len(calls) == 1
    request = calls[0]
    assert request["model"] == (model or "google/gemma-4-31b-it:free")
    assert request["response_format"] == {"type": "json_object"}
    candidates = json.loads(request["messages"][1]["content"])["candidates"]
    assert any(candidate["evidence_id"] == "risk:3" for candidate in candidates)
    assert response.status_code == expected_status
    if expected_status == 200:
        report = response.json()
        assert report["generated_by"] == "provider"
        assert [finding["evidence_id"] for finding in report["findings"]] == ["transaction:3", "risk:3"]
    else:
        assert response.json() == {"detail": "Investigation report could not be generated"}


def test_investigation_maps_unknown_and_invalid_transaction_ids(client):
    assert client.post("/investigations/999").status_code == 404
    assert client.post("/investigations/0").status_code == 422
    assert client.post(f"/investigations/{2**63}").status_code == 422


def test_api_maps_unavailable_database_to_sanitized_errors(tmp_path):
    from fraudlens.api.app import create_app

    database = tmp_path / "missing.sqlite3"
    with TestClient(create_app(database)) as client:
        listing = client.get("/transactions/suspicious")
        investigation = client.post("/investigations/1")

    assert listing.status_code == 503
    assert listing.json() == {"detail": "Transaction scores are unavailable"}
    assert investigation.status_code == 500
    assert investigation.json() == {"detail": "Investigation evidence could not be collected"}
    assert not database.exists()


def test_investigation_maps_reporting_failure_without_leaking_details(client, monkeypatch):
    from fraudlens.agents.reporting import ReportGenerationError
    from fraudlens.api import app as api

    def failed_report(database_path, transaction_id, *, provider):
        raise ReportGenerationError("private provider error")

    monkeypatch.setattr(api, "run_investigation", failed_report)
    response = client.post("/investigations/3")

    assert response.status_code == 502
    assert response.json() == {"detail": "Investigation report could not be generated"}
