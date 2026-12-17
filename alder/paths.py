"""Where the app's local-first secrets live.

The package modules sit in alder/, but .env and .plaid_token belong next
to the dashboard.py entry point at the repo root, so everything resolves
relative to this package's parent rather than each module's own folder.
"""

from pathlib import Path


def app_root():
    """The repo root: the directory holding dashboard.py and the secrets."""
    return Path(__file__).resolve().parents[1]
