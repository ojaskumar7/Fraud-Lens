"""HTTP calls made by the Streamlit dashboard."""

import httpx
from pydantic import BaseModel, ValidationError

from fraudlens.agents.reporting import InvestigationReport
from fraudlens.api.schemas import QueueFilters, SuspiciousTransactionPage


class DashboardApiError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def _request[ResponseModel: BaseModel](
    base_url: str,
    method: str,
    path: str,
    response_model: type[ResponseModel],
    *,
    params: dict[str, int | float | tuple[str, ...]] | None = None,
    timeout: float = 10.0,
) -> ResponseModel:
    try:
        response = httpx.request(
            method, f"{base_url}{path}", params=params, timeout=timeout, trust_env=False
        )
        response.raise_for_status()
        return response_model.model_validate_json(response.content)
    except httpx.HTTPStatusError as error:
        status = error.response.status_code
        raise DashboardApiError(f"The FraudLens API returned HTTP {status}.", status) from error
    except (httpx.RequestError, httpx.InvalidURL) as error:
        raise DashboardApiError("Cannot reach the FraudLens API. Check that it is running.") from error
    except ValidationError as error:
        raise DashboardApiError("The FraudLens API returned an invalid response.") from error


def list_candidates(
    base_url: str, after_id: int | None, filters: QueueFilters | None = None
) -> SuspiciousTransactionPage:
    params = filters.model_dump(exclude_defaults=True) if filters is not None else {}
    params["limit"] = 10
    if after_id is not None:
        params["after_id"] = after_id
    return _request(base_url, "GET", "/transactions/suspicious", SuspiciousTransactionPage, params=params)


def investigate(base_url: str, transaction_id: int) -> InvestigationReport:
    report = _request(
        base_url, "POST", f"/investigations/{transaction_id}", InvestigationReport, timeout=35.0
    )
    if report.transaction_id != transaction_id:
        raise DashboardApiError("The API returned a report for a different transaction.")
    return report
