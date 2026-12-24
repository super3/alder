#!/usr/bin/env python3
"""One-time Plaid setup: connect an account and save the access token.

Usage:
    python3 -m src.plaid_setup --link            open Plaid Link in a browser
    python3 -m src.plaid_setup <public_token>    exchange a token you have
    python3 -m src.plaid_setup --show            show saved token + accounts

The dashboard runs the same flow in-app: press 'a' on the Accounts page.
Requires PLAID_CLIENT_ID and PLAID_SECRET in .env (or the environment).
Each linked item's access token is appended to .plaid_token (a JSON list;
gitignored, chmod 600), so linking another card never replaces an existing one.
"""

import sys

from src import plaid
from src import plaid_link
from src.accounts import acct_balance
from src.formatting import fmt_bal

# token saving lives with the Plaid client; re-exported for the CLI + tests
save_token = plaid.save_token


def show():
    for token in plaid.load_tokens():
        print(f"access token: {token[:8]}\u2026 "
              f"(stored in {plaid.TOKEN_FILE.name})")
    print("connected accounts:")
    # renames apply here too, through the same helper the dashboard's
    # render uses, so the CLI shows what the dashboard shows
    names = plaid.load_names()
    for raw in plaid.normalized_accounts():
        a = plaid.apply_rename(raw, names)
        # same number the dashboard shows: owed balance for cards
        bal_s = fmt_bal(acct_balance(a))
        label = a.get("display_name") or a["name"]
        print(f"  {label:<32} {a['kind']:<12} {bal_s}")


def do_link(port=8765, open_browser=True):
    """Serve the Link page locally; block until a token is received."""
    try:
        plaid_link.link_access_token(port=port, open_browser=open_browser,
                                     status=print)
    except KeyboardInterrupt:
        print("\naborted")


def main(argv):
    if not argv:
        print(__doc__.strip())
        return 1
    try:
        if argv[0] == "--link":
            do_link()
            show()
        elif argv[0] == "--show":
            show()
        else:
            save_token(plaid.exchange_public_token(argv[0]))
            print("access token saved")
            show()
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
