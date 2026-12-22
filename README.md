# Alder

A local-first personal finance tracker that lives in your terminal. A dense
ANSI dashboard shows your checking accounts (via [Mercury](https://mercury.com))
and credit cards (via [Plaid](https://plaid.com)) side by side — no accounts,
no cloud database, no server. Your data is fetched straight from the
providers and never stored anywhere but your machine.

[![Test Status](https://img.shields.io/github/actions/workflow/status/super3/alder/test.yml?branch=main&label=tests)](https://github.com/super3/alder/actions/workflows/test.yml)
[![Coverage Status](https://coveralls.io/repos/github/super3/alder/badge.svg?branch=main)](https://coveralls.io/github/super3/alder?branch=main)
[![License](https://img.shields.io/badge/license-MIT-blue.svg?label=license)](LICENSE)

Pure Python standard library — zero dependencies.

## Quick start

Requires Python 3.10+ and a terminal at least ~100 columns wide.

```sh
cp .env.example .env    # fill in your Mercury API token
python3 dashboard.py
```

The Mercury token comes from your Mercury dashboard (Settings → API tokens).
It is read from `.env` or the environment; `.env` is gitignored.

### Credit cards (optional)

Credit-card data comes from Plaid. Add your Plaid keys to `.env`
(`PLAID_CLIENT_ID`, `PLAID_SECRET`, `PLAID_ENV` — sandbox or production),
then connect an account either:

- in the dashboard: press `a` (or move to the Connect tab with `→` and
  press `⏎`) — this opens
  Plaid Link in your browser and saves the access token to `.plaid_token`
  (chmod 600, gitignored). Each card you link is added to that file as its
  own token, so previously linked cards are never replaced, or
- from the CLI: `python3 -m src.plaid_setup --link` (also `--show`, or pass a
  public token to exchange it directly)

Plaid account names come from your institution and can't be changed there —
to rename a card locally, map its account id to a display name in
`.plaid_names.json` (gitignored).

## Using the dashboard

| Key | Action |
| --- | --- |
| `↑` / `↓` | select an account / scroll transactions |
| `⏎` | open account detail; on the Connect tab, start Plaid Link |
| `←` / `→` | switch tabs (Accounts / Taxes / Connect); `←` backs out of detail |
| `a` | connect a new account (Plaid Link) |
| `q` | quit |

The UI redraws every 10 seconds; API responses are cached for 1 hour
(`CACHE_TTL` in `mercury.py` / `plaid.py`). The last successful fetch is
also kept on disk (`.alder_cache.json`, chmod 600, gitignored), so the
dashboard opens instantly with your latest numbers and refreshes in the
background. The dashboard hot-reloads when `dashboard.py` or any `src/`
module changes on disk.

## Tests

```sh
python3 -m unittest discover -t . -s src/tests -v
```

The suite mocks all network calls, so it runs offline. CI runs the same
command on every push and PR via `.github/workflows/test.yml`, under
[coverage.py](https://coverage.readthedocs.io) (`.coveragerc`), and reports
the result to Coveralls — the suite is held at 100% statement coverage.

To measure coverage locally:

```sh
python3 -m pip install coverage
python3 -m coverage run -m unittest discover -t . -s src/tests
python3 -m coverage report   # add -m for missing line numbers, or `html` for a browser report
```

## Project structure

```
dashboard.py      entry point (python3 dashboard.py)
src/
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
  paths.py          where the local secrets live
  design.md         the terminal-dashboard style guide the UI follows
  tests/            unittest suite, one file per module (network mocked)
site/             static landing page deployed to GitHub Pages
```

## Website

`site/` is a single hand-written HTML file. Pushes to `main` deploy it to
GitHub Pages via `.github/workflows/deploy.yml` (no build step), served at
aldermoney.com.

## History

Alder started as a React + Express web app with a Postgres backend and Clerk
auth; it was pivoted to this local-first terminal dashboard. The old app is
preserved in git history (commits before the pivot).
