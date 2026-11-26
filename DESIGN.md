# Offerbound Design Direction: Moss & Charcoal Filter Desk

- **Dial:** `ENERGY 1 / RHYTHM 2 / MOTION 1`
- **Audience:** Everyday open-source job seekers running `offerbound` locally (`127.0.0.1`) for daily job triage, CV/cover-letter tailoring, and application Q&A prep.
- **Posture:** Calm local utility workspace. Dense enough to scan dozens of roles quickly, guided enough that first-time setup requires zero config file editing.

## Palette & Contrast Contract

- **Canvas & Surfaces:** `--bg: #1a1e1d`, `--surface: #222826`, `--surface-raised: #29312e`, `--surface-inset: #171b1a`.
- **Structural Hairlines:** `--border: #333e3a` (decorative dividers only).
- **Interactive & Status Boundaries (`>= 3:1` WCAG 1.4.11):**
  - `--border-control: #70847d` (`4.38:1` on inset, `3.78:1` on surface, `3.36:1` on raised)
  - `--ok-border: #3b8769`, `--sal-border: #8f7d34`, `--lane-border: #3f79a8`, `--warn-border: #9c7226`, `--err-border: #b85263`
- **Typography (`>= 4.5:1` WCAG 1.4.3):** `--text: #edf2f0`, `--text-secondary: #b7c6c0`, `--text-muted: #94a69f`.
- **Accent:** `--accent: #6bc49c`, `--accent-hover: #7fd2ad`, `--accent-ink: #121b17`, `--link: #7fd4ae`.

## Layout, Motion & Ergonomics

- **Typography:** Native OS UI sans stack (`15px/1.55`), `tabular-nums` on scores, counts, and timestamps. Print/PDF output (`cv.css`, `qa.html` print media) switches to crisp ink-on-paper.
- **Navigation & Onboarding:** Focused wizard header during incomplete setup; full 5-tab navigation (`Digest`, `All Jobs`, `Applied`, `Sources`, `Settings`) once setup completes.
- **Triage Workspace (`/all`):** Sticky 260px filter rail on desktop (`>= 861px`) with independent vertical scroll; single-column collapsible filter panel on mobile (`<= 860px`).
- **Touch & Zoom:** Every interactive control meets `>= 44x44px` (`min-width: 44px; min-height: 44px`), wraps text (`overflow-wrap: anywhere`), and reflows cleanly at `375px` and `200%` text zoom without horizontal scroll.
- **Motion:** Border/background transitions (`120ms ease`) only; disabled under `@media (prefers-reduced-motion: reduce)`.
