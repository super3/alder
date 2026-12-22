"""Hand-entered real estate: local JSON, no provider feed.

Alder has no real-estate data source, so properties are entered by hand
into .properties.json at the repo root. Addresses are personal data, so
the file is gitignored — like the tokens and the data cache, it never
leaves the machine.
"""

import json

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