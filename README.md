<p align="center">
  <a href="https://github.com/Fadhelbulloh/offerbound">
    <picture>
      <source srcset="https://raw.githubusercontent.com/Fadhelbulloh/offerbound/master/docs/assets/logo-dark.svg" media="(prefers-color-scheme: dark)">
      <source srcset="https://raw.githubusercontent.com/Fadhelbulloh/offerbound/master/docs/assets/logo-light.svg" media="(prefers-color-scheme: light)">
      <img src="https://raw.githubusercontent.com/Fadhelbulloh/offerbound/master/docs/assets/logo-light.svg" alt="offerbound" height="52">
    </picture>
  </a>
</p>

<p align="center">
  <strong>A personal job portal built around your CV, your visa rules, and your LLM key.</strong><br>
  Runs locally on your machine. Fetches openings daily, scores every role against your experience, checks official sponsor registers, and drafts tailored applications.
</p>

<p align="center">
  <a href="https://pypi.org/project/offerbound/"><img alt="PyPI" src="https://img.shields.io/pypi/v/offerbound?style=flat-square&color=e04f26"></a>
  <a href="https://pypi.org/project/offerbound/"><img alt="Python 3.11+" src="https://img.shields.io/pypi/pyversions/offerbound?style=flat-square"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-121316?style=flat-square"></a>
  <img alt="Local-first" src="https://img.shields.io/badge/runs-100%25%20local-0e8355?style=flat-square">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> &middot;
  <a href="#how-it-works">How it works</a> &middot;
  <a href="#what-it-does">What it does</a> &middot;
  <a href="#sources-and-tos">Sources and ToS</a> &middot;
  <a href="#privacy">Privacy</a>
</p>

<p align="center">
  <picture>
    <source srcset="https://raw.githubusercontent.com/Fadhelbulloh/offerbound/master/docs/assets/digest-dark.png" media="(prefers-color-scheme: dark)">
    <source srcset="https://raw.githubusercontent.com/Fadhelbulloh/offerbound/master/docs/assets/digest-light.png" media="(prefers-color-scheme: light)">
    <img src="https://raw.githubusercontent.com/Fadhelbulloh/offerbound/master/docs/assets/digest-light.png" alt="offerbound Morning Digest showing scored roles, visa sponsor badges, and match details" width="100%">
  </picture>
</p>

## Why run your own job portal

Public job boards are organized around employers paying for clicks. If you are looking for specific engineering roles, remote bands, or countries that sponsor visas, you end up opening ten tabs every morning, rereading listings you saw yesterday, and manually checking whether each company can actually hire you.

offerbound turns that routine into one local inbox built strictly for your background:

- Reads your actual CV (PDF or Markdown), work authorization, target countries, and preferred lanes (relocation, remote, or local).
- Pulls fresh roles from official public job APIs, RSS feeds, and company career boards you choose to watch (Greenhouse, Lever, Ashby, SmartRecruiters, Workable).
- Scores every role from 0 to 100 using your own LLM endpoint, quoting exact evidence from the posting so you see why it matched.
- Cross-checks companies against the Netherlands IND and UK Home Office sponsor registers each week.
- Separates unseen roles from ones you already opened, so morning triage takes a few minutes.

offerbound never submits an application on your behalf. It prepares the shortlist, CV, cover letter, and answers; you review and send them.

## Quick start

Requires Python 3.11 or newer on macOS or Linux.

```sh
pipx install offerbound
# or
uv tool install offerbound
```

Start the app:

```sh
offerbound
```

This starts a local web server on `http://127.0.0.1:8787/` (loopback only) and opens your browser. On first launch, an 8-step guided setup walks through your CV, job preferences, LLM endpoint (OpenAI, OpenRouter, Ollama, LM Studio, or any OpenAI-compatible API), sources, and optional Telegram bot. Every step can be changed later from Settings.

### Optional extras

PDF export uses WeasyPrint, which requires Pango on your system. Without Pango, tailored CVs and cover letters save as print-ready HTML so you can print to PDF from your browser.

```sh
brew install pango              # macOS
sudo apt install libpango-1.0-0 # Debian / Ubuntu
```

For manually added job URLs that require JavaScript to render, install the optional Playwright extra and enable `"browser": {"enabled": true}` in `~/.offerbound/config.json`:

```sh
pipx install 'offerbound[browser]'
playwright install chromium
```

## How it works

```text
  Public Job APIs & RSS     Company Watch Targets         Manual URL / Paste
  (Remotive, Himalayas,     (Greenhouse, Lever, Ashby,    (LinkedIn, Wellfound,
   Jobicy, Arbeitnow...)     SmartRecruiters, Workable)    direct postings)
             \                         |                         /
              +------------------------+------------------------+
                                       |
                                       v
              +-------------------------------------------------+
              |            Local SQLite + Registers             |
              |  Deduplicates listings, tracks seen/unread,     |
              |  matches NL IND & GOV.UK visa sponsor lists     |
              +------------------------+------------------------+
                                       |
                                       v
              +-------------------------------------------------+
              |           Your LLM (OpenAI-compatible)          |
              |  Scores 0-100 against your CV & preferences     |
              |  Assigns lane, eligibility, and quoted evidence |
              +------------------------+------------------------+
                                       |
                    +------------------+------------------+
                    |                  |                  |
                    v                  v                  v
             Morning Digest     Tailored CV & Letter   Q&A & Pipeline
           (Split inbox, light   (PDF/HTML + anti-     (Form answers,
            and dark themes)      slop review pass)     notes, stages)
```

## What it does

| Capability | Details |
| --- | --- |
| Morning Digest | Split inbox showing roles from the last 24 hours above your score threshold, grouped into unseen and seen with posting timestamps. |
| LLM ranking | Scores each role 0 to 100 against your CV with a short rationale, work lane, eligibility check, and quoted evidence from the description. |
| Sponsor registers | Matches employers against the official IND (Netherlands) and GOV.UK (United Kingdom) sponsor lists, refreshed weekly. |
| Company watches | Monitors specific career pages directly on Greenhouse, Lever, Ashby, SmartRecruiters, and Workable, plus custom RSS/Atom feeds. |
| Manual add | Add any posting by URL or pasted description, which is how you bring in LinkedIn or Wellfound listings without scraping them. |
| CV and cover letter tailoring | Generates role-specific CV and cover letter files in Markdown plus PDF (or print-ready HTML), checked for generic AI filler. |
| Application Q&A | Drafts answers to application form questions and recruiter emails. Salary answers use a market estimate while your salary floor stays local. |
| Pipeline tracking | Move roles across `new`, `shortlist`, `applied`, `screening`, `offer`, and `rejected`, with timestamped notes. |
| Per-feature models | Use one default model or override the endpoint and model independently for extraction, ranking, tailoring, and Q&A. |
| Background schedule | Runs daily fetch and rank at your chosen time while the app is running, plus optional Telegram notifications and commands. |

## Commands

| Command | Action |
| --- | --- |
| `offerbound` | Start the local server and open the browser |
| `offerbound --port 8800` | Bind to a different local port (default `8787`) |
| `offerbound --no-browser` | Start the server without opening a browser tab |
| `offerbound fetch` | Run a one-off fetch and rank from the terminal (after onboarding) |
| `offerbound version` | Print the installed version |

<details>
<summary><strong>Onboarding steps</strong></summary>

1. About you: upload a PDF CV (converted to Markdown with optional AI cleanup) or paste Markdown, then fill contact details, location, work authorization, sponsorship need, notice period, and private salary floor.
2. Job preferences: target countries, lanes (relocation, remote, local), roles, keywords, minimum digest score, and daily fetch time.
3. LLM connection: base URL, API key, and default model for any OpenAI-compatible provider, with a built-in connection test.
4. Models per feature: keep the default model or configure overrides for extract, rank, tailor, and Q&A.
5. Sources: toggle job boards, store optional API keys, and add company career pages or RSS feeds.
6. Telegram (optional): enter your bot token and chat ID, or skip.
7. PDF check: verifies whether WeasyPrint and Pango are ready.
8. Finish: runs your first fetch and rank, then opens Today's Digest.

</details>

<details>
<summary><strong>Telegram bot commands (optional)</strong></summary>

Create a bot with [@BotFather](https://t.me/BotFather), enter the token and your chat ID in onboarding or Settings, and send a test message.

```text
/list              top new jobs from the last 24h
/show <id>         job detail
/tailor <id>       tailored CV and cover letter
/qa <id>           paste form questions on the next lines of the same message
/add <url or text> add a posting
/note <id> <text>  add a note
/shortlist <id>    mark as shortlist (also /applied /screening /rejected /offer)
/help              command list
```

</details>

<details>
<summary><strong>Running in the background</strong></summary>

The daily scheduler runs while `offerbound` is active. To keep it running after closing your terminal:

```sh
nohup offerbound --no-browser > /dev/null 2>&1 &
```

Logs are written to `~/.offerbound/logs/offerbound.log` (rotated). A launchd / systemd service installer is planned for a later release.

</details>

## Sources and ToS

Checked 2026-11-26. Every job shows `via <source>` with a direct link back to the original posting.

| Source | Method | Key needed | ToS note | Checked |
| --- | --- | --- | --- | --- |
| [Remote OK](https://remoteok.com) | Public API | No | Attribution and link back required | 2026-11-26 |
| [Remotive](https://remotive.com) | Public API | No | Attribution and link back to the Remotive job page required; personal local use | 2026-11-26 |
| [We Work Remotely](https://weworkremotely.com) | Public RSS feed | No | Attribution and link back | 2026-11-26 |
| [Arbeitnow](https://www.arbeitnow.com) | Public API | No | Non-commercial, link back | 2026-11-26 |
| [Himalayas](https://himalayas.app) | Public JSON API | No | Attribution required; API only, no page scraping | 2026-11-26 |
| [Japan Dev](https://japan-dev.com) | Public listing pages | No | No terms page found; `robots.txt` allows job pages (existing integration, not reverified here) | 2026-11-26 |
| [Jobicy](https://jobicy.com) | [Public JSON API](https://jobicy.com/jobs-rss-feed) | No | [Terms](https://jobicy.com/terms-and-conditions) permit official API; credit/link back, AI analysis allowed; hourly cache, <=1 request/second, availability checks | 2026-11-26 |
| [AI Dev Jobs](https://aidevboard.com) | [Public JSON API](https://aidevboard.com/docs) | No | [Terms](https://aidevboard.com/terms) permit application use; no standalone dataset resale; hourly IP throttle (observed 200/hour) | 2026-11-26 |
| [Reed](https://www.reed.co.uk) | [Official Jobseeker API](https://www.reed.co.uk/developers/Jobseeker) | [Yes: your own API key](https://www.reed.co.uk/developers/Jobseeker#API-key) | [Private/domestic use only](https://www.reed.co.uk/policies#termsConditions), no commercial copying; disabled by default; authenticated live data not verified without a key | 2026-11-26 |
| Greenhouse, Lever, Ashby, SmartRecruiters, Workable | Public job board APIs | No | Only for companies you add as watch targets | 2026-11-26 |
| Your RSS/Atom feeds | Feed parsing | Depends on feed | You are responsible for the feed's terms | n/a |
| IND NL, GOV.UK sponsor registers | Public government data | No | See Attribution below | 2026-11-26 |

<details>
<summary><strong>Source behavior, excluded boards, and attribution</strong></summary>

### Source key and rate-limit behavior

No-key boards default on. Key-required boards default off, including on existing installations; saving a key does not automatically enable a board. Register your own key, save it on Sources or onboarding step 5, then enable the board. Blank password fields keep saved keys, and the UI displays only a masked status. Keys live under `sources.keys.<source>.<field>` in your local config. Missing keys skip requests with an "API key not set" source-run note.

New API searches use your first preferred role, supported keyword/location filters, and one 20-result page. Reed searches UK listings and does not infer visa sponsorship or remote eligibility. Jobicy retains the original listing/apply URL, caches discovery hourly in-process, spaces requests by one second, checks up to 100 saved job statuses per hour (rotating batches with persisted schedule), hides closed or unknown jobs from active views while preserving marked application history, and marks unknown status as unconfirmed (not closed). Schedule automated fetches away from minute `00`, as Jobicy requests. Rate-limit errors are not retried automatically.

### Excluded sources

Not added: Bundesagentur (automation restrictions, unofficial API); DevITjobs UK and The Muse (API/docs/terms unavailable); Adzuna (upstream exclusion not verified); Jooble (storage/AI permission and upstream exclusion unverified); Careerjet (independent job database forbidden); Findwork (terms/docs inaccessible); WhatJobs (AI use forbidden, LinkedIn partner). No LinkedIn, Glassdoor, or Indeed aggregator is integrated.

LinkedIn and Wellfound are never fetched because their terms prohibit automated access. You can still track those roles by pasting the job text manually; the URL is kept as a reference only and is never requested, even with Playwright installed.

There is no plugin system and no arbitrary site scraping. New boards are added through releases or pull requests that include a ToS check (see `CONTRIBUTING.md`).

### Attribution

Job data is provided by:

- [Remote OK](https://remoteok.com)
- [Remotive](https://remotive.com)
- [We Work Remotely](https://weworkremotely.com)
- [Arbeitnow](https://www.arbeitnow.com)
- [Himalayas](https://himalayas.app)
- [Japan Dev](https://japan-dev.com)
- [Jobicy](https://jobicy.com): listings credited and linked to their original Jobicy pages.
- [AI Dev Jobs](https://aidevboard.com): public API listings linked to the board's job pages.
- [Reed](https://www.reed.co.uk): optional official API, personal/private job search only; original Reed listing links retained.

Sponsor data:

- [IND public register of recognised sponsors](https://ind.nl/en/public-register-recognised-sponsors/public-register-regular-labour-and-highly-skilled-migrants) (Immigratie- en Naturalisatiedienst, Netherlands)
- [Register of licensed sponsors: workers](https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers) (UK Home Office), contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/)

</details>

## Privacy

- All data lives in `~/.offerbound/` (override with `OFFERBOUND_HOME`). Nothing leaves your machine except requests to the job boards, sponsor registers, your configured LLM endpoint, and Telegram if enabled.
- Your LLM API key, source API keys, and Telegram bot token are stored in `~/.offerbound/config.json` with file mode `0600`. They are never logged and never rendered back in full in the UI. Source-run errors redact plain, URL-encoded, and Basic-auth-encoded keys.
- Your salary floor stays on disk and is never sent to the LLM.
- No telemetry, no analytics, no update checks.

```text
~/.offerbound/
  config.json      profile, preferences, LLM settings, sources, telegram, schedule (mode 0600)
  offerbound.db    SQLite: jobs, ranks, seen status, pipeline status, notes
  cv/cv.md         extracted CV text
  out/             tailored CVs, cover letters, Q&A answers
  sponsors/        nl.txt, uk.txt (sponsor registers)
  logs/            offerbound.log (rotated)
```

Delete `~/.offerbound/` to start fresh.

## License

MIT. See [LICENSE](LICENSE).
