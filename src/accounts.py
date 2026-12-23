"""Account model: classification, labels, balances, and local ordering."""

import json

from src.paths import app_root

ORDER_FILE = app_root() / ".account_order.json"


def load_order():
    """Account IDs in preferred order; [] when missing/unusable.

    .account_order.json holds a JSON list of account ids. Listed
    accounts come first within their category (CASH / CREDIT CARDS),
    in file order; unlisted accounts keep their fetch order after them.
    """
    try:
        data = json.loads(ORDER_FILE.read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [x for x in data if isinstance(x, str) and x.strip()]


def apply_order(items):
    """Stable-sort (account, txns) pairs so preferred ids come first."""
    order = load_order()
    if not order:
        return items
    rank = {aid: i for i, aid in enumerate(order)}
    return sorted(items, key=lambda at: rank.get(at[0].get("id"), len(rank)))


def is_credit(acct):
    kind = str(acct.get("kind", "")).lower()
    typ = str(acct.get("type", "")).lower()
    return "credit" in kind or "credit" in typ


def is_cash(acct):
    """Cash-equivalent accounts only — loans/investments stay out of CASH."""
    kind = str(acct.get("kind", "")).lower()
    return kind in ("checking", "depository", "savings")


def acct_balance(acct):
    """Balance to display: credit cards → what you owe (current balance,
    negative after a refund), cash accounts → available balance."""
    if is_credit(acct):
        bal = acct.get("currentBalance")
        return bal if bal is not None else (acct.get("availableBalance") or 0)
    return acct.get("availableBalance") or acct.get("currentBalance") or 0


def acct_label(acct):
    """'Checking • 0000' -> 'Mercury Checking' (first word, provider prefix).

    Accounts carrying a display_name (a local Plaid rename) show it as-is.
    """
    if acct.get("display_name"):
        return acct["display_name"]
    nick = (acct.get("nickname") or acct.get("name") or "ACCOUNT").strip()
    words = nick.split()
    first = words[0].capitalize() if words else "Account"
    provider = acct.get("provider") or "Mercury"
    return f"{provider} {first}"


def acct_tail(acct):
    num = acct.get("accountNumber", "")
    return f"••{num[-4:]}" if num else ""
