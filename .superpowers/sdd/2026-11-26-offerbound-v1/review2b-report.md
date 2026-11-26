# Owner review follow-up 2b

Base: `8504495`, branch `master`. Local commit only; no dependencies added.

## Changes

- `/api/add`: validate before enqueue; immediate 400 for empty input, non-string fields, blocked URL without pasted text. Shared `enqueue_add` uses `kind=add`, `feature=extract`, host/pasted-text label, `(add, url or sha1(text)[:12])` dedupe. Completed result is `{"id": job_id}`; JS redirects to `/job/<id>`. Task-bar links use the result ID, not the dedupe key.
- Telegram `/add`: uses the same server queue, returns `Queued, I'll message you when done`, sends `Added. /show <id>` from the queued function after success. Existing no-server helper behavior retained.
- Step 1 cleanup: queues `kind=cleanup`, `feature=extract`, dedupe `(cleanup, cv)`. POST re-renders with the background notice and `data-poll-task`. Result is `{"cv_markdown": text}`. JS fills the textarea without saving; failures/cancellation appear in the step's alert. Polling survives long queues and temporary disconnections.
- Cancellation propagates through cleanup rather than becoming an error. Extraction checks cancellation before saving a job; cleanup checks before returning text.
- Each enqueue prunes finished tasks older than one hour. Active tasks stay. Worker tolerates pruned cancelled queue entries; task listing snapshots the dictionary under its lock. Retention ceiling documented with `ponytail:`.
- `pipeline.run_daily` exclusively creates `run/fetch.lock` with `os.O_EXCL`, reclaims locks older than two hours, removes its own lock in `finally`. CLI now calls `run_daily`, preserves ranked counts, prints `A fetch is already running.` and exits 1 on contention. Server/scheduler already use `run_daily`, so the lock covers both processes.

## Verification

- Initial targeted red run: 13 failures exposing synchronous add/cleanup, missing pruning, missing shared fetch lock.
- JS regression red run: cleanup stopped polling after 120 attempts; disconnected state lacked feedback. Fixed. Reconnection regression also reproduced stale error display, then fixed.
- Final `uv run pytest -q`: **332 passed**, including seven Node-backed executions of the actual `_JS` using a minimal DOM/network harness. No added Node package; these tests skip if Node is unavailable.
- HTTP tests cover queued result shapes, dedupe, immediate validation, cancellation without job persistence, cleanup friendly errors, unchanged saved CV, Telegram completion notification, no configured API key in task JSON, pruning.
- Pipeline/CLI tests cover second-run rejection, stale-lock recovery, lock presence during work, exception cleanup, CLI exit/message and untouched competing lock.
- JS behavior checks: queued add redirects; cleanup updates only textarea; errors/cancellation show alerts; queued cleanup continues beyond 120 polls; disconnection shows feedback; reconnection clears feedback and applies result. Real browser click-through not performed.
- `git diff --check`: clean.

## Limits

- Cancellation remains cooperative: an in-flight provider request finishes before cancellation is observed.
- Fetches lasting over two hours can be treated as stale, matching the requested lock expiry. Process crashes leave a lock until that expiry.
- Task history is in-memory. Cleanup results are not saved unless the user submits Save. Telegram task failures remain visible in the task bar; completion messages are sent on success only, consistent with existing queued Telegram actions.
- Connection-test pings remain the existing inline onboarding validation; this follow-up changes add/cleanup generation paths only.
