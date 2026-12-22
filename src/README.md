# Alder source

Module map for this package — see the [repo README](../README.md) for
usage, setup, and the key bindings.

```
app.py            main loop: signals, redraw cadence, hot reload
views.py          screen construction and rendering
keys.py           keypress handling
state.py          shared UI state
fetching.py       background Mercury/Plaid data fetching
linking.py        in-app Plaid Link flow
mercury.py        Mercury API client (checking)
plaid.py          Plaid API client (credit cards), normalized to Mercury's shapes
plaid_link.py     Plaid Link browser handshake
plaid_setup.py    one-time Plaid Link CLI for saving the access token
accounts.py       account model: classification, labels, balances
transactions.py   transaction rows and tax matching
terminal.py       ANSI primitives: colors, boxes, sizing
formatting.py     money and date formatting
cache.py          TTL cache; envfile.py  .env parsing
localcache.py     last successful fetch, so cold starts are instant
properties.py     hand-entered real estate (.properties.json, local only)
paths.py          where the local secrets live
design.md         the terminal-dashboard style guide the UI follows
tests/            unittest suite, one file per module (network mocked)
```