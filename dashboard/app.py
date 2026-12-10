"""Browse review candidates and run investigations in Streamlit."""

import os
from dataclasses import dataclass, field
from pathlib import Path

import streamlit as st

from dashboard.client import DashboardApiError, investigate, list_candidates
from fraudlens.agents.reporting import InvestigationReport
from fraudlens.api.schemas import QueueFilters, SuspiciousTransaction, SuspiciousTransactionPage
from fraudlens.data.paysim import TRANSACTION_TYPES


@dataclass
class _ReviewSession:
    api_url: str
    cursors: list[int | None] = field(default_factory=lambda: [None])
    page: SuspiciousTransactionPage | None = None
    selected: SuspiciousTransaction | None = None
    report: InvestigationReport | None = None
    queue_error: str | None = None
    queue_hidden: bool = False
    filters: QueueFilters = field(default_factory=QueueFilters)


def _load_queue(
    session: _ReviewSession, cursors: list[int | None], filters: QueueFilters | None = None
) -> None:
    filters = session.filters if filters is None else filters
    try:
        page = list_candidates(session.api_url, cursors[-1], filters)
    except DashboardApiError as error:
        session.queue_error = (
            "This page is no longer available. Refresh the queue."
            if error.status_code == 422 else str(error)
        )
        return
    session.filters = filters
    session.cursors = cursors
    session.page = page
    session.selected = None
    session.report = None
    session.queue_error = None
    st.session_state.pop("candidate", None)


def _set_queue_filters(session: _ReviewSession, filters: QueueFilters) -> None:
    st.session_state.update(
        queue_min_score=filters.min_score, queue_max_score=filters.max_score,
        queue_transaction_types=list(filters.transaction_types),
        queue_min_amount=filters.min_amount_cents / 100,
    )
    _load_queue(session, [None], filters)


def _apply_queue_filters(session: _ReviewSession) -> None:
    filters = QueueFilters(
        min_score=st.session_state.queue_min_score,
        max_score=st.session_state.queue_max_score,
        transaction_types=st.session_state.queue_transaction_types,
        min_amount_cents=round(st.session_state.queue_min_amount * 100),
    )
    if filters.min_score > filters.max_score:
        session.queue_error = "Minimum score must be at or below maximum score."
        return
    _load_queue(session, [None], filters)


def _render_queue_filters(session: _ReviewSession) -> None:
    filters = session.filters
    st.button("Scores below 99", key="below_99", on_click=_set_queue_filters,
              args=(session, QueueFilters(max_score=98.99)), width="stretch")
    with st.expander("Queue filters", expanded=True), st.form("queue_filters", border=False):
        low, high = st.columns(2)
        low.number_input("Minimum score", 0.0, 100.0, float(filters.min_score), step=0.01,
                         format="%.2f", key="queue_min_score")
        high.number_input("Maximum score", 0.0, 100.0, float(filters.max_score), step=0.01,
                          format="%.2f", key="queue_max_score")
        st.multiselect("Transaction types", sorted(TRANSACTION_TYPES),
                       default=list(filters.transaction_types), key="queue_transaction_types",
                       format_func=lambda kind: kind.replace("_", " ").title(), placeholder="All types")
        st.number_input("Minimum amount (PaySim units)", 0.0, float(2**46),
                        filters.min_amount_cents / 100, step=1.0, format="%.2f", key="queue_min_amount")
        apply, reset = st.columns(2)
        apply.form_submit_button("Apply filters", key="apply_queue_filters", type="primary",
                                 on_click=_apply_queue_filters, args=(session,), width="stretch")
        reset.form_submit_button("Reset", key="reset_queue_filters", on_click=_set_queue_filters,
                                 args=(session, QueueFilters()), width="stretch")


def _render_queue(session: _ReviewSession) -> SuspiciousTransaction | None:
    st.subheader("Review queue")
    st.caption(f"Ranked by review score · {session.filters.min_score:g}–{session.filters.max_score:g}")
    _render_queue_filters(session)

    if session.page is None and session.queue_error is None:
        with st.spinner("Loading the review queue…"):
            _load_queue(session, [None])
    if session.queue_error is not None:
        st.error(session.queue_error)

    selected = None
    page = session.page
    if page is not None and page.transactions:
        candidates = {transaction.id: transaction for transaction in page.transactions}
        if "candidate" not in st.session_state and session.selected is not None:
            st.session_state.candidate = session.selected.id

        transaction_id = st.radio(
            "Select a transaction",
            options=list(candidates),
            format_func=lambda transaction_id: f"#{transaction_id:,}",
            captions=[
                f"{item.transaction_type.replace('_', ' ').title()} · Score {item.risk_score:.2f}"
                for item in candidates.values()
            ],
            key="candidate",
            label_visibility="collapsed",
            width="stretch",
        )
        selected = candidates[transaction_id]
        st.caption(f"Page {len(session.cursors)} · {len(candidates)} on this page")
    elif page is not None:
        st.info("No transactions match these filters.")

    next_cursor = page.next_after_id if page is not None else None
    previous, following = st.columns(2)
    previous.button(
        "Previous page", key="previous_page", disabled=len(session.cursors) <= 1,
        on_click=_load_queue, args=(session, session.cursors[:-1]), width="stretch",
    )
    following.button(
        "Next page", key="next_page", disabled=next_cursor is None,
        on_click=_load_queue, args=(session, [*session.cursors, next_cursor]), width="stretch",
    )
    st.button(
        "Refresh queue", key="refresh_queue", on_click=_load_queue, args=(session, [None]),
        width="stretch",
    )
    return selected


def _format_amount(cents: int) -> str:
    units, remainder = divmod(cents, 100)
    return f"{units:,}.{remainder:02d}"


def _render_report(report: InvestigationReport) -> None:
    st.subheader("Investigation report")
    if report.generated_by == "stub":
        st.caption("Generated by the offline stub")
    else:
        st.caption("Generated with the live reporting provider")

    st.markdown("#### Findings")
    finding_numbers = {}
    for number, finding in enumerate(report.findings, start=1):
        finding_numbers[finding.evidence_id] = number
        with st.container(key=f"report-finding-{number}"):
            st.text(f"{number}. {finding.statement}")
            transaction_ids = ", ".join(
                f"#{transaction_id:,}" for transaction_id in finding.transaction_ids
            )
            st.caption(f"Cited transactions · {transaction_ids}")

    with st.expander("Cited transactions"):
        st.dataframe(
            [
                {
                    "Transaction ID": transaction.id,
                    "Step": transaction.step,
                    "Type": transaction.transaction_type,
                    "Origin": transaction.origin_account,
                    "Destination": transaction.destination_account,
                    "Amount": _format_amount(transaction.amount_cents),
                }
                for transaction in report.transactions
            ],
            width="stretch",
            hide_index=True,
        )

    st.markdown("#### Recommended actions")
    for number, action in enumerate(report.recommended_actions, start=1):
        with st.container(key=f"report-action-{number}"):
            st.text(action.description)
            numbers = ", ".join(
                str(finding_numbers[evidence_id]) for evidence_id in action.evidence_ids
            )
            st.caption(f"Based on findings {numbers}")

    with st.expander("Uncertainty", expanded=True):
        for note in report.uncertainty:
            st.text(note)


def _render_investigation(session: _ReviewSession, selected: SuspiciousTransaction) -> None:
    with st.container(border=True, key="transaction-panel"):
        st.subheader(f"Transaction #{selected.id:,}")
        st.caption(f"{selected.transaction_type.replace('_', ' ').title()} · PaySim step {selected.step}")
        amount, review = st.columns(2)
        amount.metric("Amount (PaySim units)", _format_amount(selected.amount_cents))
        review.metric("Review score", f"{selected.risk_score:.2f} / 100")
        with st.container(key="transaction-accounts"):
            origin, destination = st.columns(2)
            with origin:
                st.caption("Origin account")
                st.text(selected.origin_account)
            with destination:
                st.caption("Destination account")
                st.text(selected.destination_account)
        if st.button("Run investigation", key="run_investigation", type="primary"):
            session.report = None
            with st.spinner("Collecting evidence and generating the report…"):
                try:
                    session.report = investigate(session.api_url, selected.id)
                except DashboardApiError as error:
                    st.error(f"Investigation failed. {error}")
                else:
                    if not session.queue_hidden:
                        session.queue_hidden = True
                        st.rerun()

    if session.report is not None and session.report.transaction_id == selected.id:
        with st.container(border=True, key="report-panel"):
            _render_report(session.report)


def main() -> None:
    st.set_page_config(page_title="FraudLens", layout="wide")
    api_url = os.getenv("FRAUDLENS_API_URL", "http://127.0.0.1:8000").rstrip("/")
    session = st.session_state.get("review_session")
    if session is None or session.api_url != api_url:
        session = _ReviewSession(api_url)
        st.session_state.review_session = session
        st.session_state.pop("candidate", None)

    st.html(Path(__file__).with_name("styles.css"))
    st.html(
        """<header class="fraudlens-header">
          <div>
            <p>Transaction review</p>
            <h1>FraudLens</h1>
          </div>
          <span>PaySim · Simulated data</span>
        </header>"""
    )
    with st.container(key="review-workspace"):
        st.button(
            "Show review queue" if session.queue_hidden else "Hide review queue",
            key="toggle_review_queue",
            on_click=setattr,
            args=(session, "queue_hidden", not session.queue_hidden),
        )
        if session.queue_hidden:
            investigation = st.container()
        else:
            queue, investigation = st.columns([1, 2.25], gap="medium")
            with queue, st.container(border=True, key="review-queue"):
                session.selected = _render_queue(session)
        if session.selected is not None:
            with investigation:
                _render_investigation(session, session.selected)


if __name__ == "__main__":
    main()
