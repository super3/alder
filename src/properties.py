"""Hand-entered real estate: local JSON, no provider feed.

Alder has no real-estate data source, so properties are entered by hand
into .properties.json at the repo root. Addresses are personal data, so
the file is gitignored — like the tokens and the data cache, it never
leaves the machine.
"""

import json
import re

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


def monthly_balance(prop, data):
    """Average net per month across the months with activity, else None.

    Rent in, costs out: a rental reads positive, an owner-occupied home
    negative. Returns None when nothing matches so the caller can skip
    the figure rather than show a misleading zero.
    """
    matches = matched_txns(prop, data)
    if not matches:
        return None
    months = set()
    total = 0.0
    for _acct, t, _cat in matches:
        total += t.get("amount") or 0
        month = (t.get("postedAt") or t.get("createdAt") or "")[:7]
        if month:
            months.add(month)
    if not months:
        return None
    return total / len(months)