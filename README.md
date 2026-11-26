# offerbound

Local-first job hunt copilot. Your CV, your LLM key, your machine.

Fetches jobs from boards that allow automated access, ranks them against your CV with an LLM, flags visa sponsors, tailors CV and cover letter, drafts answers to application questions, and tracks status. Everything runs on your computer. Nothing is hosted, nothing is shared.

## Install

Python 3.11 or newer, macOS or Linux.

```sh
pipx install offerbound
# or
uv tool install offerbound
```

PDF output needs Pango. Without it, tailored documents are saved as print-ready HTML and you use "Save as PDF" in your browser.

```sh
brew install pango              # macOS
sudo apt install libpango-1.0-0 # Debian / Ubuntu
```

Optional browser extraction for job pages that do not render without JavaScript:

```sh
pipx install 'offerbound[browser]'
playwright install chromium
```

Then set `"browser": {"enabled": true}` in `~/.offerbound/config.json`.

## First run

```sh
offerbound
```

Starts a local server on `http://127.0.0.1:8787/` (bound to loopback only) and opens your browser. First run walks through onboarding:

1. About you: CV (PDF or Markdown), contact, location, work authorization, sponsorship need, notice period, private salary floor.
2. Job preferences: countries, lanes (relocation / remote / local), roles, keywords, minimum score, daily fetch time.
3. LLM connection: any OpenAI-compatible endpoint (OpenAI, OpenRouter, Ollama, LM Studio, ...). Test connection.
4. Models per feature: default model, optional overrides for extract / rank / tailor / qa.
5. Sources: toggle boards, save optional source API keys, add career pages to watch.
6. Telegram (optional): your own bot token + chat ID, or skip.
7. PDF check: reports whether WeasyPrint works.
8. Finish: first fetch and rank, then the digest opens.

Every step can be reopened later from Settings.

## Commands

| Command | What it does |
|---|---|
| `offerbound` | Start the server and open the browser |
| `offerbound --port 8800` | Use another port (default 8787) |
| `offerbound --no-browser` | Start without opening a browser |
| `offerbound fetch` | One-off fetch + rank from the terminal (onboarding must be complete) |
| `offerbound version` | Print the version |

## Features

- Fetch from the boards below plus your own watch targets (company career pages on Greenhouse, Lever, Ashby, SmartRecruiters, Workable) and RSS/Atom feeds.
- Rank: LLM score 0 to 100 with reason, lane, eligibility and evidence.
- Sponsor signal: company matched against the IND (Netherlands) and GOV.UK (United Kingdom) sponsor registers, refreshed weekly.
- Digest: last 24h above your score threshold, 30-day "all" view, applied view.
- Manual add by URL or pasted text. This is the only path for LinkedIn and Wellfound jobs.
- Tailor: CV and cover letter rendered to PDF (or HTML), passed through an anti-slop check.
- QA: answers to pasted application questions and an email draft. Salary answers use an LLM estimate; your floor stays local.
- Status tracking: `new`, `shortlist`, `applied`, `screening`, `rejected`, `offer`, with notes.
- Scheduler: daily fetch + rank at the time set in onboarding step 2 (or Settings), weekly sponsor refresh. Runs only while the app runs.

offerbound never submits an application for you. It prepares material; you apply.

## Sources and ToS

Checked 2026-11-26. Each job card shows "via <source>" with a link back to the original posting.

| Source | Method | Key needed | ToS note | Checked |
|---|---|---|---|---|
| [Remote OK](https://remoteok.com) | Public API | No | Attribution and link back required | 2026-11-26 |
| [Remotive](https://remotive.com) | Public API | No | Attribution and link back to the Remotive job page required; personal local use | 2026-11-26 |
| [We Work Remotely](https://weworkremotely.com) | Public RSS feed | No | Attribution and link back | 2026-11-26 |
| [Arbeitnow](https://www.arbeitnow.com) | Public API | No | Non-commercial, link back | 2026-11-26 |
| [Himalayas](https://himalayas.app) | Public JSON API | No | Attribution required; API only, no page scraping | 2026-11-26 |
| [Japan Dev](https://japan-dev.com) | Public listing pages | No | No terms page found; `robots.txt` allows job pages (existing integration, not reverified here) | 2026-11-26 |
| [Jobicy](https://jobicy.com) | [Public JSON API](https://jobicy.com/jobs-rss-feed) | No | [Terms](https://jobicy.com/terms-and-conditions) permit official API; credit/link back, AI analysis allowed; hourly cache, ≤1 request/second, availability checks | 2026-11-26 |
| [AI Dev Jobs](https://aidevboard.com) | [Public JSON API](https://aidevboard.com/docs) | No | [Terms](https://aidevboard.com/terms) permit application use; no standalone dataset resale; hourly IP throttle (observed 200/hour) | 2026-11-26 |
| [Reed](https://www.reed.co.uk) | [Official Jobseeker API](https://www.reed.co.uk/developers/Jobseeker) | [Yes: your own API key](https://www.reed.co.uk/developers/Jobseeker#API-key) | [Private/domestic use only](https://www.reed.co.uk/policies#termsConditions), no commercial copying; disabled by default; authenticated live data not verified without a key | 2026-11-26 |
| Greenhouse, Lever, Ashby, SmartRecruiters, Workable | Public job board APIs | No | Only for companies you add as watch targets | 2026-11-26 |
| Your RSS/Atom feeds | Feed parsing | Depends on feed | You are responsible for the feed's terms | — |
| IND NL, GOV.UK sponsor registers | Public government data | No | See Attribution | 2026-11-26 |

No-key boards default on. Key-required boards default off, including existing installations; saving a key does not enable a board. Register your own key, save it on Sources or onboarding step 5, then enable the board. Blank password fields retain saved keys; UI displays only a masked status. Keys live under `sources.keys.<source>.<field>` in the local config. Missing keys skip requests with an “API key not set” source-run note.

New API searches use the first preferred role, supported keyword/location filters, one 20-result page. Reed searches UK listings; it does not infer visa sponsorship or remote eligibility. Jobicy retains the original listing/apply URL, caches discovery hourly in-process, spaces requests by one second, checks up to 100 saved job statuses per hour (rotating batches; schedule persisted), hides closed/unknown jobs from active views while preserving marked application history. Unknown status is labeled unconfirmed, not closed. Schedule automated fetches away from minute `00`, as Jobicy requests. No automatic retry on rate-limit errors.

Not added: Bundesagentur (automation restrictions, unofficial API); DevITjobs UK and The Muse (API/docs/terms unavailable); Adzuna (upstream exclusion not verified); Jooble (storage/AI permission and upstream exclusion unverified); Careerjet (independent job database forbidden); Findwork (terms/docs inaccessible); WhatJobs (AI use forbidden, LinkedIn partner). No LinkedIn, Glassdoor, or Indeed aggregator is intentionally integrated.

LinkedIn and Wellfound are never fetched. Their terms prohibit automated access. You can add those jobs by pasting the text; the URL is stored as a reference only and is not requested, even with Playwright installed.

There is no plugin system and no arbitrary site scraping. New boards are added through releases or pull requests that include the ToS check (see `CONTRIBUTING.md`).

## Attribution

Job data is provided by:

- [Remote OK](https://remoteok.com)
- [Remotive](https://remotive.com)
- [We Work Remotely](https://weworkremotely.com)
- [Arbeitnow](https://www.arbeitnow.com)
- [Himalayas](https://himalayas.app)
- [Japan Dev](https://japan-dev.com)
- [Jobicy](https://jobicy.com) — listings credited and linked to their original Jobicy pages.
- [AI Dev Jobs](https://aidevboard.com) — public API listings linked to the board's job pages.
- [Reed](https://www.reed.co.uk) — optional official API, personal/private job search only; original Reed listing links retained.

Sponsor data:

- [IND public register of recognised sponsors](https://ind.nl/en/public-register-recognised-sponsors/public-register-regular-labour-and-highly-skilled-migrants) (Immigratie- en Naturalisatiedienst, Netherlands)
- [Register of licensed sponsors: workers](https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers) (UK Home Office), contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/)

## Privacy

- All data lives in `~/.offerbound/` (override with `OFFERBOUND_HOME`). Nothing leaves your machine except the requests you configured: job boards, the sponsor registers, your LLM endpoint, and Telegram if enabled.
- Your LLM API key, source API keys, and Telegram bot token are stored in `~/.offerbound/config.json` with file mode `0600`. They are never logged and never rendered back in full in the UI. Source-run errors redact plain, URL-encoded, and Basic-auth-encoded source keys.
- Your salary floor is stored locally and never sent to the LLM.
- No telemetry, no analytics, no update checks.

## Data layout

```
~/.offerbound/
  config.json      profile, preferences, LLM settings, sources, telegram, schedule (mode 0600)
  offerbound.db    SQLite: jobs, ranks, status, notes
  cv/cv.md         extracted CV text
  out/             tailored CVs, cover letters, QA answers
  sponsors/        nl.txt, uk.txt (sponsor registers)
  logs/            offerbound.log (rotated)
```

Delete the directory to start over.

## Telegram (optional)

Create a bot with [@BotFather](https://t.me/BotFather), enter the token and your chat ID in onboarding, send a test message. Commands:

```
/list              top new jobs from the last 24h
/show <id>         job detail
/tailor <id>       tailored CV and cover letter
/qa <id>           followed by the form questions on the next lines of the same message
/add <url or text> add a posting
/note <id> <text>  add a note
/shortlist <id>    mark as shortlist (also /applied /screening /rejected /offer)
/help              this message
```

## Running in the background

The scheduler only runs while the app runs. To keep it up after closing the terminal:

```sh
nohup offerbound --no-browser > /dev/null 2>&1 &
```

Logs go to `~/.offerbound/logs/offerbound.log`. A launchd / systemd service installer is planned for a later release.

## License

MIT. See `LICENSE`.
