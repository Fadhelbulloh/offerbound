# Contributing

## Dev setup

```sh
git clone https://github.com/Fadhelbulloh/offerbound
cd offerbound
uv sync
uv run pytest -q
```

Run from source:

```sh
OFFERBOUND_HOME=$(mktemp -d) uv run offerbound --no-browser
```

Tests must pass before every commit. Network and LLM calls are stubbed in tests; do not add tests that hit the internet.

## Adding a job source

Only sources whose terms of service or API documentation allow automated access are accepted. A pull request that adds a source must include, in its description:

1. Link to the source's ToS / API terms page.
2. The clause that permits (or does not prohibit) automated access, quoted verbatim.
3. The date you checked it.
4. Any conditions (attribution, link back, non-commercial) and how the code meets them (`TOS_NOTE` in the module, link back on the card).

Sources that prohibit scraping or automated collection are not added, regardless of technical feasibility. LinkedIn and Wellfound stay manual-paste only.

A source module in `offerbound/sources/` exposes `LABEL`, `HOME`, `TOS_NOTE` and `fetch()`; it must use an official API or feed, never page scraping unless `robots.txt` explicitly allows it and no API exists. Add a fixture-based test in `tests/`.

## No personal data

- Fixtures and tests must not contain real names, emails, phone numbers, CVs, API keys or chat IDs. Use obvious placeholders.
- Do not commit anything from `~/.offerbound/`.
- Run this before opening a PR; it must print nothing:

```sh
grep -rnE "sk-[A-Za-z0-9]{10,}|[0-9]{9,}:[A-Za-z0-9_-]{30,}" --exclude-dir=.git --exclude-dir=.venv .
```

## Style

- Python 3.11+, stdlib first. Add a dependency only when it saves real code.
- Small diffs. No abstractions for one caller.
- Commit messages: `type: short summary` (`feat:`, `fix:`, `docs:`, `test:`).
