#!/usr/bin/env python3
"""Alder — a local-first terminal dashboard for personal finances.

Entry point; the app lives in the alder/ package:

    alder/app.py         main loop: signals, redraw cadence, hot reload
    alder/views.py       screen construction and rendering
    alder/keys.py        keypress handling
    alder/state.py       shared UI state
    alder/fetching.py    background Mercury/Plaid data fetching
    alder/linking.py     in-app Plaid Link flow
    alder/mercury.py     Mercury API client (checking)
    alder/plaid.py       Plaid API client (credit cards)
    alder/plaid_link.py  Plaid Link browser handshake
    alder/accounts.py    account model: classification, labels, balances
    alder/transactions.py  transaction rows and tax matching
    alder/terminal.py    ANSI primitives: colors, boxes, sizing
    alder/formatting.py  money and date formatting
    alder/cache.py       TTL cache; alder/envfile.py  .env parsing
    alder/paths.py       where the local secrets live
"""

from alder.app import main

if __name__ == "__main__":
    main()
