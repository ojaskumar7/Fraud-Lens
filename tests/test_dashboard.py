from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from fraudlens.api.app import create_app
from fraudlens.data.paysim import import_paysim
from fraudlens.data.repository import detection_transaction, replace_detection_results


_DASHBOARD = str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py")


@pytest.fixture
def http_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source = tmp_path / "paysim.csv"
    source.write_text(
        "step,type,amount,nameOrig,oldbalanceOrg,newbalanceOrig,nameDest,"
        "oldbalanceDest,newbalanceDest,isFraud,isFlaggedFraud\n"
        + "".join(f"1,TRANSFER,120.25,C{i},0,0,D{i},0,0,0,0\n" for i in range(1, 13)),
        encoding="utf-8",
    )
    database = tmp_path / "paysim.sqlite3"
    import_paysim(source, database)
    with detection_transaction(database) as connection:
        replace_detection_results(
            connection, b"", "{}", [(i, 0.75, 75.0, None) for i in range(1, 13)]
        )
    monkeypatch.setenv("FRAUDLENS_API_URL", "http://fraudlens.test")
    with TestClient(create_app(database)) as client:
        yield client


def test_dashboard_browses_candidates_and_renders_report_for_current_selection(
    http_api, monkeypatch,
):
    calls = []

    def request(method, url, *, params, **kwargs):
        parts = urlsplit(url)
        assert parts.netloc == "fraudlens.test"
        calls.append((method, parts.path))
        return http_api.request(method, parts.path, params=params)

    monkeypatch.setattr(httpx, "request", request)
    dashboard = AppTest.from_file(_DASHBOARD).run()

    assert not dashboard.exception
    assert not dashboard.error
    assert dashboard.radio(key="candidate").value == 12
    assert [item.value for item in dashboard.subheader] == ["Review queue", "Transaction #12"]
    assert all(method == "GET" for method, _ in calls)

    dashboard.button(key="toggle_review_queue").click().run()
    assert not dashboard.radio
    assert [item.value for item in dashboard.subheader] == ["Transaction #12"]
    dashboard.button(key="toggle_review_queue").click().run()
    dashboard.radio(key="candidate").set_value(11).run()

    dashboard.button(key="run_investigation").click().run()
    assert not dashboard.exception
    assert not dashboard.error
    assert not dashboard.radio
    assert dashboard.button(key="toggle_review_queue").label == "Show review queue"
    assert any("offline stub" in item.value.lower() for item in dashboard.caption)
    assert any("Transaction 11 records TRANSFER" in item.value for item in dashboard.text)
    assert "Cited transactions" in [item.label for item in dashboard.expander]
    assert list(dashboard.dataframe[0].value["Transaction ID"]) == [11]
    assert calls.count(("POST", "/investigations/11")) == 1

    dashboard.button(key="toggle_review_queue").click().run()
    assert dashboard.radio(key="candidate").value == 11
    assert any("Transaction 11 records TRANSFER" in item.value for item in dashboard.text)
    dashboard.radio(key="candidate").set_value(12).run()
    assert all("Transaction 11 records TRANSFER" not in item.value for item in dashboard.text)
    assert len(calls) == 2

    dashboard.button(key="next_page").click().run()
    assert not dashboard.error
    assert dashboard.radio(key="candidate").value == 2
    assert dashboard.button(key="next_page").disabled
    dashboard.button(key="previous_page").click().run()
    assert dashboard.radio(key="candidate").value == 12


def test_dashboard_applies_score_filters_to_the_full_queue_and_resets_paging(http_api, monkeypatch):
    def request(method, url, *, params, **kwargs):
        return http_api.request(method, urlsplit(url).path, params=params)

    monkeypatch.setattr(httpx, "request", request)
    dashboard = AppTest.from_file(_DASHBOARD).run()
    dashboard.button(key="next_page").click().run()
    assert dashboard.radio(key="candidate").value == 2

    dashboard.number_input(key="queue_max_score").set_value(74.99)
    dashboard.button(key="apply_queue_filters").click().run()
    assert not dashboard.exception
    assert not dashboard.radio
    assert dashboard.button(key="previous_page").disabled
    assert "No transactions match" in dashboard.info[0].value

    dashboard.button(key="below_99").click().run()
    assert dashboard.radio(key="candidate").value == 12
    assert dashboard.number_input(key="queue_max_score").value == 98.99

    dashboard.button(key="reset_queue_filters").click().run()
    assert dashboard.radio(key="candidate").value == 12
    assert dashboard.number_input(key="queue_max_score").value == 100.0


def test_dashboard_recovers_from_connection_failure(http_api, monkeypatch):
    def unavailable(method, url, **kwargs):
        raise httpx.ConnectError("private connection details")

    monkeypatch.setattr(httpx, "request", unavailable)
    dashboard = AppTest.from_file(_DASHBOARD).run()
    assert not dashboard.exception
    assert "Cannot reach the FraudLens API" in dashboard.error[0].value
    assert "private" not in dashboard.error[0].value
    assert not dashboard.radio

    def request(method, url, *, params, **kwargs):
        return http_api.request(method, urlsplit(url).path, params=params)

    monkeypatch.setattr(httpx, "request", request)
    dashboard.button(key="refresh_queue").click().run()
    assert not dashboard.error
    assert dashboard.radio(key="candidate").value == 12


def test_failed_investigation_clears_the_previous_report(http_api, monkeypatch):
    fail_reports = False

    def request(method, url, *, params, **kwargs):
        if method == "POST" and fail_reports:
            return httpx.Response(502, request=httpx.Request(method, url))
        return http_api.request(method, urlsplit(url).path, params=params)

    monkeypatch.setattr(httpx, "request", request)
    dashboard = AppTest.from_file(_DASHBOARD).run()
    dashboard.button(key="run_investigation").click().run()
    assert any("Transaction 12 records TRANSFER" in item.value for item in dashboard.text)

    fail_reports = True
    dashboard.button(key="run_investigation").click().run()

    assert not dashboard.exception
    assert "Investigation failed" in dashboard.error[0].value
    assert "Investigation report" not in [item.value for item in dashboard.subheader]
    assert all("Transaction 12 records TRANSFER" not in item.value for item in dashboard.text)


@pytest.mark.parametrize("broken_reference", ["finding", "transaction"])
def test_dashboard_rejects_inconsistent_report_references(http_api, monkeypatch, broken_reference):
    def request(method, url, *, params, **kwargs):
        response = http_api.request(method, urlsplit(url).path, params=params)
        if method == "GET":
            return response
        report = response.json()
        if broken_reference == "finding":
            report["recommended_actions"][0]["evidence_ids"] = ["missing:finding"]
        else:
            report["findings"][0]["transaction_ids"] = [999]
        return httpx.Response(200, json=report, request=response.request)

    monkeypatch.setattr(httpx, "request", request)
    dashboard = AppTest.from_file(_DASHBOARD).run()
    dashboard.button(key="run_investigation").click().run()

    assert not dashboard.exception
    assert "invalid response" in dashboard.error[0].value
    assert "Investigation report" not in [item.value for item in dashboard.subheader]
