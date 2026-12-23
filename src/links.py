"""Cross-account transaction links: transfers and card payments.

A payment that leaves one account and lands in another shows up twice —
once as an outflow, once as an inflow, the same amount to the cent and a
day or two apart. Matching on amount, sign, and date flags both sides so
the dashboard can draw a link marker; descriptions are deliberately not
used, since banks label the two sides differently (e.g. "CHASE CREDIT
CRD EPAY" vs "Payment Thank You-Mobile").
"""

from datetime import date

LINK_WINDOW_DAYS = 3   # the two sides post within a few days of each other


def link_map(data):
    """(account id, transaction id) pairs that look like one transfer.

    `data` is the state list of (account, txns). Two transactions link
    when they sit in different accounts, carry equal-and-opposite
    amounts, and post within LINK_WINDOW_DAYS of each other.
    """
    by_amount = {}
    for acct, txns in data:
        for t in txns:
            cents = round(abs(t.get("amount") or 0) * 100)
            if cents:
                by_amount.setdefault(cents, []).append((acct, t))
    linked = set()
    for group in by_amount.values():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                (a1, t1), (a2, t2) = group[i], group[j]
                if a1.get("id") == a2.get("id"):
                    continue                       # same account: no transfer
                if (t1.get("amount") or 0) * (t2.get("amount") or 0) >= 0:
                    continue                       # need opposite signs
                d1 = (t1.get("postedAt") or "")[:10]
                d2 = (t2.get("postedAt") or "")[:10]
                if not d1 or not d2:
                    continue
                try:
                    delta = abs((date.fromisoformat(d1)
                                 - date.fromisoformat(d2)).days)
                except ValueError:
                    continue
                if delta <= LINK_WINDOW_DAYS:
                    linked.add((a1.get("id"), t1.get("id")))
                    linked.add((a2.get("id"), t2.get("id")))
    return linked