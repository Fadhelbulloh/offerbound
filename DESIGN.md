# Offerbound Design Direction: Morning Signal Studio

- **Audience:** Everyday open-source job seekers running `offerbound` locally (`127.0.0.1`) for energizing morning job triage, CV/cover-letter tailoring, and application Q&A prep.
- **Posture:** Crisp editorial studio workspace. Hairline borders, flat panels, zero card-in-card nesting, Light default with a neutral Dark mode toggle (`localStorage['ob-theme']`), and restrained vermilion accents reserved for unseen roles, high-conviction matches (`85+`), and primary actions.

## Brand & Typography

- **Brand Lockup:** Custom geometric compass/signal SVG mark inside a vermilion tile + `offerbound` wordmark set in `Bricolage Grotesque` (700 weight, `-0.03em` tracking, graceful system fallback offline).
- **UI Body:** `Inter` (`14px / 1.5`) with native system sans fallback; `JetBrains Mono` / system monospace for paths and logs.
- **Tabular Alignment:** Every score, badge count, salary, and posting timestamp uses `font-variant-numeric: tabular-nums`.

## Palette Contract (Light Default + Dark Toggle)

| Token | Light (`:root` / `[data-theme="light"]`) | Dark (`[data-theme="dark"]`) | Purpose |
|---|---|---|---|
| `--page` | `#f4f5f7` | `#0c0d10` | App canvas |
| `--panel` | `#ffffff` | `#13151a` | Primary flat surfaces |
| `--rail` | `#fbfbfc` | `#101216` | Left navigation sidebar |
| `--subtle` | `#f8f9fb` | `#181b21` | Section headers, inputs, neutral chips |
| `--ink` | `#121316` | `#f2f3f5` | Primary typography |
| `--ink-2` | `#4b4e57` | `#b8bcc6` | Secondary copy |
| `--muted` | `#595d68` | `#969ba8` | Metadata and timestamps (`>= 6:1`) |
| `--accent` | `#e04f26` | `#f0653c` | Unseen dot, active stripe, focus ring |
| `--accent-btn` | `#c83e17` (`#fff` ink) | `#f0653c` (`#0c0d10` ink) | Primary CTA fill (`>= 5:1` WCAG AA) |
| `--accent-soft` | `#e04f261c` | `#f0653c29` | High-score (`85+`) pill & unseen badge fill |
| `--ok` | `#0e8355` | `#34c48b` | Confirmed eligibility, salary, offer |
| `--warn` | `#a66b00` | `#f0b030` | Likely eligibility, screening |
| `--err` | `#c72e3b` | `#f26872` | Ineligible, rejected, errors |

## Layout, Triage & Accessibility

- **Single-Sidebar App Shell:** Permanent `220px` left sidebar on desktop (`>= 861px`) with brand lockup, live nav badges (`N new` unseen count), today's date, fetch health, and Light/Dark toggle. Collapses into a slide-in drawer below `860px`.
- **Morning Digest Split Inbox (`/`):** Groups roles into `UNSEEN TODAY` and `SEEN EARLIER (24H)` with exact posting timestamps (`Posted Today · HH:MM`, falling back to `Fetched ...`), auto-marks roles seen on click via `POST /api/seen`, and supports manual `Mark seen` / `Mark unread` + `Mark all seen` (`POST /api/seen/all`).
- **Single-Sidebar All Jobs (`/all`):** Uses a horizontal `.filter-bar` with quick segmented links (`All`, `Unseen`, `Shortlist`, `Applied`) and flat hairline `.job-row` items.
- **Frameless Setup & Settings:** Distraction-free centered onboarding during initial setup with an 8-segment visual progress bar; flat hairline sections on `/settings` and `/sources`.
- **Floating Task Dock (`#task-bar`):** High-contrast bottom-right floating dock polling `/api/tasks` with cooperative cancellation.
- **Motion & Focus:** Subtle `120–160ms` transitions disabled under `@media (prefers-reduced-motion: reduce)`; crisp `:focus-visible` accent outlines; zero `innerHTML`.
