#!/usr/bin/env python3
"""Alder — a local-first terminal dashboard for personal finances.

Entry point; the app lives in the src/ package:

    src/app.py         main loop: signals, redraw cadence, hot reload
    src/views.py       screen construction and rendering
    src/keys.py        keypress handling
    src/state.py       shared UI state
    src/fetching.py    background Mercury/Plaid data fetching
    src/linking.py     in-app Plaid Link flow
    src/mercury.py     Mercury API client (checking)
    src/plaid.py       Plaid API client (credit cards)
    src/plaid_link.py  Plaid Link browser handshake
    src/accounts.py    account model: classification, labels, balances
    src/transactions.py  transaction rows and tax matching
    src/terminal.py    ANSI primitives: colors, boxes, sizing
    src/formatting.py  money and date formatting
    src/cache.py       TTL cache; src/envfile.py  .env parsing
    src/paths.py       where the local secrets live
"""

from src.app import main

if __name__ == "__main__":
    main()
