"""Money and date formatting for the dashboard."""

from datetime import datetime

from alder.terminal import GREEN, GREY, RED, YELLOW


def fmt_bal(bal):
    """'$1,234.56' / '-$600.33' — sign before the dollar sign."""
    return f"-${-bal:,.2f}" if bal < 0 else f"${bal:,.2f}"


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


def age_secs(iso):
    dt = parse_dt(iso)
    if dt is None:
        return None
    return (datetime.now(dt.tzinfo) - dt).total_seconds()


def age_color(iso):
    secs = age_secs(iso)
    if secs is None:
        return GREY
    if secs < 86400:
        return GREEN
    if secs < 7 * 86400:
        return YELLOW
    return RED
