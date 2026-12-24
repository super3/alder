"""The finance list's selectable rows: CASH, then CREDIT CARDS, then properties.

One source of truth for what the selection spans, so the key handler and
the renderer can never disagree about how many rows exist (they used to
count independently, and a drift would open a blank detail view or push
the selection past the end of the list).
"""

from src import properties
from src.accounts import apply_order, is_cash, is_credit


def navigable(data):
    """(cash, credit, properties) in selection order.

    Hidden kinds (loans, investments) are filtered out here: they are not
    navigable at all. Properties come last and follow .properties.json
    file order.
    """
    cash = apply_order([d for d in data if is_cash(d[0])])
    credit = apply_order([d for d in data if is_credit(d[0])])
    return cash, credit, properties.load()


def count(data):
    """How many rows the list selection spans."""
    cash, credit, props = navigable(data)
    return len(cash) + len(credit) + len(props)