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


def is_rental(prop):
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
        if not is_rental(prop):
            continue
        for _acct, t, category in matched_txns(prop, data):
            if category:
                out.append((_acct, t, category))
    return out


# the canonical breakdown categories per property type, in display
# order, and the keywords that bucket a pattern's category label into
# each; first match wins, so "Rent income" lands in RENT on its "rent"
# keyword. Insurance is the one category named per type — a rental's is
# landlord insurance, an owner-occupied home's is homeowner's insurance
# — and the same "insur" keyword buckets both into their type's label.
_RENTAL_CATEGORIES = [
    ("RENT", ("rent", "income")),
    ("PROPERTY TAX", ("tax",)),
    ("LANDLORD INSURANCE", ("insur",)),
    ("HOA FEES", ("hoa",)),
    ("MAINTENANCE", ("maint", "repair", "upkeep")),
]
_HOME_CATEGORIES = [
    ("PROPERTY TAX", ("tax",)),
    ("HOMEOWNER'S INSURANCE", ("insur",)),
    ("HOA FEES", ("hoa",)),
    ("MAINTENANCE", ("maint", "repair", "upkeep")),
]
_OTHER = "OTHER"


def _declared_categories(prop):
    """The property's declared breakdown rows, in display order, or None.

    "categories" in .properties.json lists the property's breakdown rows
    in display order — canonical names pass through the keyword buckets,
    extra names (association dues, jurisdiction-split property taxes)
    become rows of their own — each entry a bare string (monthly) or an
    object with a "name" and an optional "period" of "annual". Without
    the field, the canonical category set for the property type applies.
    """
    declared = prop.get("categories")
    if not isinstance(declared, list):
        return None
    out = []
    for entry in declared:
        if isinstance(entry, str) and entry.strip():
            out.append((entry.strip(), None))
        elif (isinstance(entry, dict)
              and isinstance(entry.get("name"), str)
              and entry["name"].strip()):
            out.append((entry["name"].strip(),
                        "annual" if entry.get("period") == "annual"
                        else None))
    return out or None


def breakdown_category(category, rental, extras=()):
    """The row a pattern's category label lands in.

    An exact (case-insensitive) match against the property's declared
    extra rows wins; otherwise the keyword buckets apply, and anything
    unmatched lands in OTHER.
    """
    if not category:
        return _OTHER
    low = category.strip().lower()
    for name, _period in extras:
        if low == name.lower():
            return name
    for name, keywords in _RENTAL_CATEGORIES if rental else _HOME_CATEGORIES:
        if any(k in low for k in keywords):
            return name
    return _OTHER


def _annual_rows(prop, extras, rental):
    """Rows that read as annual: declared with "period": "annual", or
    fed by a pattern marked "period": "annual"."""
    annual = {name for name, period in extras if period == "annual"}
    patterns = prop.get("patterns")
    if isinstance(patterns, list):
        for p in patterns:
            if (isinstance(p, dict) and p.get("period") == "annual"
                    and isinstance(p.get("category"), str)):
                annual.add(breakdown_category(p["category"], rental, extras))
    return annual


def _coverage(data):
    """(partial, current) month strings to exclude from averages.

    The month the data starts in is partial when the earliest
    transaction lands mid-month (providers keep a history floor, not a
    month boundary); the current month is still in flight.
    """
    dates = [t.get("postedAt") or t.get("createdAt") or ""
             for _a, txns in data for t in txns]
    earliest = min((d for d in dates if d), default="")
    partial = earliest[:7] if earliest and earliest[8:10] > "01" else None
    current = date.today().isoformat()[:7]
    return partial, current


def category_breakdown(prop, data, year=None):
    """(category, monthly rate, year-to-date total, is annual) for a property.

    Figures cover one calendar year — the current year to date by
    default, or `year` when given — so the box never silently blends
    years: in January the figures are that January's. Every matched
    transaction is bucketed by its pattern's category label — for a
    rental: rent, property tax, landlord insurance, HOA fees,
    maintenance; for an owner-occupied home: property tax, homeowner's
    insurance, HOA fees, maintenance — and anything else (utilities,
    uncategorized matches) lands in OTHER. Every category, OTHER
    included, is listed, zeros included, so an untracked bill is
    visible at a glance.

    The monthly rate is the category's total over the complete months it
    was active in that year (the partial first month of the data and the
    in-flight current month excluded), so a one-off or ramp-up month
    never dilutes it. The yearly figure is the actual year-to-date total
    — every match this year, in-flight month included — so a non-recurring
    charge shows the same figure in both columns and recurring ones show
    what they really cost this year rather than a ×12 projection. A bill
    marked "period": "annual" has its monthly rate as the accrual — the
    complete months' total divided by 12.
    """
    year = date.today().year if year is None else year
    year_s = str(year)
    rental = is_rental(prop)
    declared = _declared_categories(prop)
    annual = _annual_rows(prop, declared or [], rental)
    matches = [(_a, t, c) for _a, t, c in matched_txns(prop, data)
               if (t.get("postedAt") or t.get("createdAt") or "")[:4]
               == year_s]
    partial, current = _coverage(data)
    totals, months, ytd = {}, {}, {}
    for _acct, t, cat in matches:
        bucket = breakdown_category(cat, rental, declared or [])
        month = (t.get("postedAt") or t.get("createdAt") or "")[:7]
        # the year-to-date total counts every match this year; the rate
        # window excludes the partial and in-flight months
        ytd[bucket] = ytd.get(bucket, 0.0) + (t.get("amount") or 0)
        if month and month not in (partial, current):
            totals[bucket] = totals.get(bucket, 0.0) + (t.get("amount") or 0)
            months.setdefault(bucket, set()).add(month)
    # rows in display order: the declared list when the property has
    # one, else the canonical set. A bucket nothing declared can still
    # hold money, so it is appended rather than hidden; OTHER is last
    if declared is not None:
        names = [name for name, _p in declared]
        names += [b for b in totals if b != _OTHER and b not in names]
        if _OTHER not in names:
            names.append(_OTHER)
    else:
        names = [name for name, _k in (_RENTAL_CATEGORIES if rental
                                       else _HOME_CATEGORIES)]
        names.append(_OTHER)
    out = []
    for name in names:
        m = months.get(name)
        if not m:
            rate = 0.0          # nothing landed in a complete month
        elif name in annual:
            rate = totals[name] / 12   # the year's bill, as an accrual
        else:
            rate = totals[name] / len(m)
        out.append((name, rate, ytd.get(name, 0.0), name in annual))
    return out


def monthly_balance(prop, data):
    """The property's steady-state monthly net, or None when unknown.

    Rent in, costs out: a rental reads positive, an owner-occupied home
    negative. Each category contributes its total over the months it was
    actually active in — the same per-category rates the breakdown box
    shows — so the two figures always add up. A category active in only
    part of the covered period is not diluted by the months before it
    started (a ramp-up month where only one bill had begun would
    otherwise drag the figure down), and the partial first month of the
    data and the in-flight current month are excluded. Returns None
    when nothing matched or no month is complete, so the caller can skip
    it rather than show a misleading zero.
    """
    matches = matched_txns(prop, data)
    if not matches:
        return None
    partial, current = _coverage(data)
    active = False
    for _acct, t, _cat in matches:
        month = (t.get("postedAt") or t.get("createdAt") or "")[:7]
        if month and month not in (partial, current):
            active = True
            break
    if not active:
        return None
    return sum(rate for _n, rate, _y, _a in category_breakdown(prop, data))