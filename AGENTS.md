# Agent instructions

Standing rules for AI sessions working in this repository.

## Never commit sensitive information

This repo is a personal finance tool wired to real bank accounts. Before
committing, make sure code, tests, and comments contain none of:
personal names, street addresses, account numbers or last-four digits,
HOA/property/merchant names, real transaction descriptors, tokens, or
API keys. Use obvious placeholders in fixtures instead: `Sample Person`,
`1 Sample St`, `Checking • 0000`, `HOA 1234`, `Sample Rent`,
`Test Merchant`.

The local data files are gitignored and must stay that way — never
`git add -f` any of them: `.env`, `.plaid_token`, `.alder_cache.json`,
`.plaid_names.json`, `.plaid_sync.json`, `.properties.json`,
`.account_order.json`.

## Never commit or push without explicit instructions

Do not run `git commit` or `git push` unless the user explicitly asks
for it in their message. Finishing a code change does not imply
permission to commit it. When in doubt, leave the change in the working
tree and ask.
