"""Account model: classification, labels, and the balance to display."""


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
