# Agent instructions

Standing rules for AI sessions working in this repository.

## Never commit sensitive information

This repo is a personal finance tool wired to real bank accounts. Before
committing, make sure code, tests, comments, and commit messages contain
none of: personal names, street addresses, account numbers or last-four
digits, HOA/property/merchant names, real transaction descriptors, real
institution names used as sample data (Mercury, the app's own integration
excepted), tokens, or API keys. Use obvious placeholders in fixtures
instead: `Sample Person`, `1 Sample St`, `Checking • 0000`, `HOA 1234`,
`Sample Rent`, `Test Merchant`, `Sample Store`, `Sample Heights HOA`.

Figures derived from real data count too. A balance, transaction amount,
monthly figure, or any statistic you see while debugging with the live
data files is sensitive even though it is computed rather than copied —
generalize it in commit messages and comments ("dragging the figure well
below the property's real monthly net") instead of quoting it. Real values
in terminal output or in conversation are fine; they must never reach a
tracked file or a commit message.

Before every commit — and before telling the user a change is ready to
push:

1. Scan the staged diff and the commit message itself; messages get
   pushed too.
2. Cross-check the staged content against the local data files: grep for
distinctive strings from `.properties.json`, `.plaid_names.json`,
`.alder_cache.json`, and `.plaid_sync.json` (addresses, descriptors,
account ids, names). None may appear in a tracked file.
3. If sensitive data turns up in pre-existing tracked files (e.g. a real
merchant name in a test fixture or a quoted statement descriptor in a
docstring), replace it with a placeholder or flag it to the user — never
leave it silently just because it predates your change.

The local data files are gitignored and must stay that way — never
`git add -f` any of them: `.env`, `.plaid_token`, `.alder_cache.json`,
`.plaid_names.json`, `.plaid_sync.json`, `.properties.json`,
`.account_order.json`, `.taxes.json`.

## Keep tests at 100% coverage

The suite covers every statement in the app, and CI enforces it:
`coverage report --fail-under=100` fails the build on any drop. Before
committing, run the suite the same way CI does:

    python3 -m coverage run -m unittest discover -t . -s src/tests
    python3 -m coverage report --fail-under=100

New code ships with its tests in the same change; a commit that drops
coverage below 100% is not done.

## Never commit or push without explicit instructions

Do not run `git commit` or `git push` unless the user explicitly asks
for it in their message. Finishing a code change does not imply
permission to commit it. When in doubt, leave the change in the working
tree and ask.
