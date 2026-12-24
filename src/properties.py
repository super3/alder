"""Hand-entered real estate: local JSON, no provider feed.

Alder has no real-estate data source, so properties are entered by hand
into .properties.json at the repo root. Addresses are personal data, so
the file is gitignored — like the tokens and the data cache, it never
leaves the machine.
"""

import json
import re
from datetime import date

from src.paths import app_root

PROPERTIES_FILE = app_root() / ".properties.json"


def load():
    """Every tracked property, in file order; [] when missing/unusable.

    The file is a JSON list of objects, each with at least an
    "address"; entries without one are skipped.
    """
    try:
        data = json.loads(PROPERTIES_FILE.read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [p for p in data if isinstance(p, dict) and p.get("address")]


def _patterns(prop):
    """(regex, category) pairs from a property's patterns, normalized.

    A pattern is either a bare regex string or an object with a "match"
    regex and an optional "category" label shown in the property view
    (e.g. {"match": "Sample Heights HOA", "category": "HOA fee"}). Anything
    else is skipped.
    """
    pats = prop.get("patterns")
    if not isinstance(pats, list):
        return []
    out = []
    for p in pats:
        if isinstance(p, str):
            out.append((p, None))
        elif isinstance(p, dict) and isinstance(p.get("match"), str):
            category = p.get("category")
            out.append((p["match"],
                        category if isinstance(category, str) else None))
    return out


def _first_match(description, prop):
    """(matched, category) for the first pattern matching description.

    Patterns are case-insensitive regexes; an invalid one is skipped,
    never fatal to the render.
    """
    if not description:
        return False, None
    for pattern, category in _patterns(prop):
        try:
            if re.search(pattern, description, re.IGNORECASE):
                return True, category
        except re.error:
            continue
    return False, None


def match_property(description, prop):
    """True when any of the property's patterns matches the description."""
    return _first_match(description, prop)[0]


def matched_category(description, prop):
    """Category of the first pattern matching the description, else None.

    None means either "no pattern matched" or "matched, uncategorized";
    callers that must tell the two apart use matched_txns/_first_match.
    """
    return _first_match(description, prop)[1]


def matched_txns(prop, data):
    """(account, txn, category) triples whose description matches.

    Newest first. `data` is the state list of (account, txns); both the
    cleaned description and the raw bank description are searched, so a
    pattern matches whichever spelling the bank sends. The category is
    the matched pattern's label, or None when it has none.
    """
    out = []
    for acct, txns in data:
        for t in txns:
            matched, category = _first_match(t.get("description"), prop)
            if not matched:
                matched, category = _first_match(t.get("bankDescription"),
                                                 prop)
            if matched:
                out.append((acct, t, category))
    out.sort(key=lambda pair: pair[1].get("postedAt") or "", reverse=True)
    return out


# a pattern category that reads as money coming in (e.g. "Rent income");
# word-bounded on both sides so "Current", "parent", or "Rental fee"
# never trip the "rent" branch
_INCOME_RE = re.compile(r"\b(?:income|rent)\b", re.IGNORECASE)


def _is_rental(prop):
    """True when a property earns rent: one of its patterns carries an
    income category (e.g. "Rent income").

    That marker separates a rental from an owner-occupied home: a
    rental's matched costs are deductions against its rent, while the
    home's HOA fees and utilities are personal costs that belong in no
    tax figure.
    """
    return any(category and _INCOME_RE.search(category)
               for _pattern, category in _patterns(prop))


def rental_tax_txns(props, data):
    """(account, txn, category) triples for the taxes view.

    For every rental property: the rent income and the deductible
    expenses that offset it — each categorized match of the property's
    patterns, labelled with the pattern's category (HOA fee, Utilities,
    …). Uncategorized matches are left out, and owner-occupied
    properties never contribute: their costs are not deductions.
    """
    out = []
    for prop in props:
        if not _is_rental(prop):
            continue
        for _acct, t, category in matched_txns(prop, data):
            if category:
                out.append((_acct, t, category))
    return out


def monthly_balance(prop, data):
    """Average net per month across complete months, else None.

    Rent in, costs out: a rental reads positive, an owner-occupied home
    negative. A month only counts when it is complete: the month the
    data starts in is partial when the earliest transaction lands
    mid-month (providers keep a history floor, not a month boundary),
    and the current month is still in flight — either would dilute the
    figure. Returns None when nothing matches or no month is complete,
    so the caller can skip it rather than show a misleading zero.

    A rental further skips months it earned no rent in: a tenant-
    transition month carrying only a stray utility bill would otherwise
    drag the average far below the property's real monthly net. Costs
    inside an earning month still count.
    """
    matches = matched_txns(prop, data)
    if not matches:
        return None
    rental = _is_rental(prop)
    # coverage starts at the earliest transaction anywhere in the data;
    # that month counts as complete only when coverage begins on the 1st
    dates = [t.get("postedAt") or t.get("createdAt") or ""
             for _a, txns in data for t in txns]
    earliest = min((d for d in dates if d), default="")
    partial = earliest[:7] if earliest and earliest[8:10] > "01" else None
    current = date.today().isoformat()[:7]
    # the months a rental earned rent in: only those represent it
    earning = set()
    if rental:
        for _acct, t, cat in matches:
            month = (t.get("postedAt") or t.get("createdAt") or "")[:7]
            if month and cat and _INCOME_RE.search(cat):
                earning.add(month)
    months, total = set(), 0.0
    for _acct, t, _cat in matches:
        month = (t.get("postedAt") or t.get("createdAt") or "")[:7]
        if not month or month in (partial, current):
            continue
        if rental and month not in earning:
            continue  # transition month: no rent earned in it
        total += t.get("amount") or 0
        months.add(month)
    if not months:
        return None
    return total / len(months)