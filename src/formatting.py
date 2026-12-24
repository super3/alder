"""Money and date formatting for the dashboard."""

from datetime import datetime


def fmt_bal(bal):
    """'$1,234.56' / '-$600.33' — sign before the dollar sign."""
    return f"-${-bal:,.2f}" if bal < 0 else f"${bal:,.2f}"


def fmt_signed(n):
    """'+1,234.56' / '-1,234.56' — always-signed amount, no currency mark.

    Transaction rows show every figure's sign (an unsigned amount is
    ambiguous); balances and totals use fmt_bal instead.
    """
    return f"{'-' if n < 0 else '+'}{abs(n):,.2f}"


def parse_dt(iso):
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def date_str(iso):
    """Actual date with year: 'Aug 10, 2026'."""
    dt = parse_dt(iso)
    if dt is None:
        return "?"
    return dt.strftime("%b %d, %Y")


