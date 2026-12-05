"""Shared feature schema for PaySim training and scoring."""

from sqlite3 import Row

from fraudlens.data.paysim import TRANSACTION_TYPES


_TYPE_ORDER = tuple(sorted(TRANSACTION_TYPES))
_TYPE_INDICATORS = {
    kind: tuple(int(kind == candidate) for candidate in _TYPE_ORDER)
    for kind in _TYPE_ORDER
}
FEATURE_NAMES = ("amount_cents", *(f"type_{kind.lower()}" for kind in _TYPE_ORDER))


def transaction_features(transaction: Row) -> tuple[int, ...]:
    """Encode one validated PaySim row in FEATURE_NAMES order."""
    kind = transaction["transaction_type"]
    try:
        indicators = _TYPE_INDICATORS[kind]
    except KeyError as error:
        raise ValueError(f"Unsupported PaySim transaction type: {kind!r}") from error
    return (transaction["amount_cents"], *indicators)
