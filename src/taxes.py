"""2026 tax rates and a rough estimate of the tax on tracked income.

Federal figures come from Rev. Proc. 2025-32 (irs.gov), the 2026
inflation-adjustment release: the § 1 rate tables and the § 63(c)(2)
standard deductions. Georgia's flat rate and standard deduction are the
2025 values — the 2026 figures could not be verified from dor.ga.gov
from this machine; confirm at https://dor.ga.gov and update below. The
estimate is deliberately rough: income minus the standard deduction,
then each tax applied — it ignores itemized deductions, credits, and
qualified business income.

The filing status and any non-rental annual income (wages, interest, …)
come from .taxes.json at the repo root — gitignored, because they are
personal figures that must never be committed:

    {"filing_status": "single", "other_income": 0}

Without the file the estimate assumes single filing and no other
income — which understates the federal figure for anyone with wage
income the dashboard cannot see.
"""

from src.jsonfile import read_json
from src.paths import app_root

CONFIG_FILE = app_root() / ".taxes.json"

# (bracket upper bound, rate) in ascending order; the last bound is
# unbounded. Federal, taxable years beginning in 2026 (Rev. Proc.
# 2025-32 § 1, Tables 1-4).
FEDERAL_BRACKETS = {
    "single": [(12400, 0.10), (50400, 0.12), (105700, 0.22), (201775, 0.24),
               (256225, 0.32), (640600, 0.35), (float("inf"), 0.37)],
    "married_filing_jointly": [(24800, 0.10), (100800, 0.12), (211400, 0.22),
                               (403550, 0.24), (512450, 0.32), (768700, 0.35),
                               (float("inf"), 0.37)],
    "married_filing_separately": [(12400, 0.10), (50400, 0.12), (105700, 0.22),
                                  (201775, 0.24), (256225, 0.32), (384350, 0.35),
                                  (float("inf"), 0.37)],
    "head_of_household": [(17700, 0.10), (67450, 0.12), (105700, 0.22),
                          (201750, 0.24), (256200, 0.32), (640600, 0.35),
                          (float("inf"), 0.37)],
}

# § 63(c)(2), 2026 (Rev. Proc. 2025-32 § .14)
STANDARD_DEDUCTIONS = {
    "single": 16100,
    "married_filing_jointly": 32200,
    "married_filing_separately": 16100,
    "head_of_household": 24150,
}

# Filing status and other income come from .taxes.json; see the module
# docstring. Falling back to single filing with no other income keeps a
# missing file a soft default rather than a crash.
def _config():
    cfg = read_json(CONFIG_FILE, dict)
    status = cfg.get("filing_status")
    if status not in FEDERAL_BRACKETS:
        status = "single"
    other = cfg.get("other_income")
    if isinstance(other, bool) or not isinstance(other, (int, float)) \
            or other < 0:
        other = 0.0
    return status, float(other)


def filing_status():
    """The configured filing status (single when unset or invalid)."""
    return _config()[0]


def other_income():
    """Declared non-rental annual income (0 when unset)."""
    return _config()[1]


def federal_tax(taxable_income, status=None):
    """Progressive federal tax on taxable income."""
    status = status or filing_status()
    tax = 0.0
    lower = 0.0
    for upper, rate in FEDERAL_BRACKETS[status]:
        if taxable_income <= lower:
            break
        tax += (min(taxable_income, upper) - lower) * rate
        lower = upper
    return tax


def georgia_tax(taxable_income):
    """Georgia's flat tax on income above its standard deduction."""
    return max(0.0, taxable_income) * GEORGIA_FLAT_RATE


# Georgia flat rate and standard deduction: 2025 values, NOT verified
# for 2026 — confirm at https://dor.ga.gov
GEORGIA_FLAT_RATE = 0.0519
GEORGIA_STANDARD_DEDUCTION = 12000


def estimate(rental_income, status=None):
    """A rough estimate of the tax on the year's tracked income.

    Income is the year-to-date rental net plus the declared non-rental
    annual income. Federal taxable income is that minus the federal
    standard deduction; Georgia's is minus the Georgia standard
    deduction. Returns the income, the federal taxable amount, each tax,
    and the total.
    """
    status = status or filing_status()
    income = rental_income + other_income()
    federal_taxable = max(0.0, income - STANDARD_DEDUCTIONS[status])
    georgia_taxable = max(0.0, income - GEORGIA_STANDARD_DEDUCTION)
    fed = federal_tax(federal_taxable, status)
    ga = georgia_tax(georgia_taxable)
    return {"income": income, "taxable": federal_taxable, "federal": fed,
            "georgia": ga, "total": fed + ga}