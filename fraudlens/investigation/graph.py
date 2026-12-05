"""Analyze a bounded transaction neighborhood with NetworkX."""

from pathlib import Path

import networkx as nx
from pydantic import BaseModel

from fraudlens.investigation.evidence import (
    HISTORY_LIMIT,
    InvestigationEvidence,
    TransactionEvidence,
    collect_account_history,
)


class AccountLinks(BaseModel):
    account_id: str
    transaction_ids: list[int]


class ConnectedAccount(AccountLinks):
    hops: int


class AccountCluster(BaseModel):
    account_ids: list[str]
    transaction_ids: list[int]


class GraphFindings(BaseModel):
    transaction_id: int
    max_hops: int
    history_limit: int
    truncated_accounts: list[str]
    connected_accounts: list[ConnectedAccount]
    shared_neighbors: list[AccountLinks]
    clusters: list[AccountCluster]
    transactions: list[TransactionEvidence]


def _find_clusters(network: nx.Graph, transactions: nx.MultiDiGraph) -> list[AccountCluster]:
    core = nx.k_core(network, k=2)
    components = sorted(sorted(component) for component in nx.connected_components(core))
    return [
        AccountCluster(
            account_ids=accounts,
            transaction_ids=sorted(
                transaction_id
                for origin, destination, transaction_id in transactions.subgraph(accounts).edges(
                    keys=True
                )
                if origin != destination
            ),
        )
        for accounts in components
    ]


def analyze_transaction_graph(
    database_path: Path, evidence: InvestigationEvidence
) -> GraphFindings:
    """Extend the stored anchor histories one hop and describe the observed graph."""
    anchor = evidence.transaction
    anchors = {anchor.origin_account, anchor.destination_account}
    transactions = {
        transaction.id: transaction
        for history in evidence.account_histories
        for transaction in history.transactions
    }
    transactions[anchor.id] = anchor
    truncated = {history.account_id for history in evidence.account_histories if history.truncated}
    first_hop = {
        account
        for transaction in transactions.values()
        for account in (transaction.origin_account, transaction.destination_account)
    } - anchors
    for account in sorted(first_hop):
        history = collect_account_history(database_path, account, anchor)
        transactions.update((transaction.id, transaction) for transaction in history.transactions)
        if history.truncated:
            truncated.add(account)

    directed = nx.MultiDiGraph()
    directed.add_edges_from(
        (transaction.origin_account, transaction.destination_account, transaction.id)
        for transaction in transactions.values()
    )
    links = directed.to_undirected(as_view=True)
    network = nx.Graph(links)
    network.remove_edges_from(nx.selfloop_edges(network))
    distances = nx.multi_source_dijkstra_path_length(network, anchors, weight=None)
    connected = [
        ConnectedAccount(
            account_id=account,
            hops=hops,
            transaction_ids=sorted(
                transaction_id
                for previous in network[account]
                if distances[previous] == hops - 1
                for transaction_id in links[account][previous]
            ),
        )
        for account, hops in sorted(distances.items(), key=lambda pair: (pair[1], pair[0]))
        if hops > 0
    ]

    shared = []
    if len(anchors) == 2:
        origin, destination = anchor.origin_account, anchor.destination_account
        shared = [
            AccountLinks(
                account_id=account,
                transaction_ids=sorted([*links[origin][account], *links[destination][account]]),
            )
            for account in sorted(nx.common_neighbors(network, origin, destination))
        ]

    return GraphFindings(
        transaction_id=anchor.id,
        max_hops=2,
        history_limit=HISTORY_LIMIT,
        truncated_accounts=sorted(truncated),
        connected_accounts=connected,
        shared_neighbors=shared,
        clusters=_find_clusters(network, directed),
        transactions=[transactions[transaction_id] for transaction_id in sorted(transactions)],
    )
