## 3. Morning pipeline + scheduling

### 3a. Morning cron sequence

`morning_cron.sh` (in-container cron, 4:30 AM ET) POSTs `/api/morning` with `Bearer API_KEY`; `routes_morning.api_morning` runs `morning.build_morning()` on a thread, then ends the Exec panel's sidecar thread.

![Morning pipeline sequence](../arch/03-morning.svg)

- **Each step is isolated** (`_run_step`): a failure lands in `errors[<step>]`, the rest still run.
  Steps: `backup`, `retrospective`, `recalibrate`, `purge_stale`, `gcal_import`, `prune_cron` (drops
  `data/cron/*.log` older than 30 days), `purge_done_todos`, `host_cron`, `dedupe_notes`.
- **The three passes over the long-term notes** (`retrospective`, `purge_stale`, `dedupe_notes`)
  write through `small_stores.replace_seen_notes`: a note Exec adds while the model answers is kept,
  and a duplicate check that names no note to keep changes nothing (since 2026-12-28; both lost
  notes before).
- **One lock for the small files** (`small_stores.editing`, since 2026-12-31): `profile.json` and
  `exec_todos.json` are each written from several threads, so every edit reads, changes and saves
  under it. `/debug` sends the one note it changes, not its whole list (an old page dropped what
  Exec noted since), and Exec's `update_context` removes or replaces only when `match` names one
  note (a short word sits inside many, and all of them went).
- **`backup` runs first** (`_backup_board`): `rd.json` and `profile.json` are gzipped to
  `data/backups/YYYY-MM-DD__<name>.json.gz`, before the run edits either. A repeat run keeps the
  day's first copy, and copies older than 30 days are dropped. To restore one, `gunzip -c` it over
  the live file. The copies sit on the same disk, so they cover a bad write, not a lost disk.
- **One encrypted copy a night leaves the server** (owner rule, 2026-12-22):
  `scripts/board-offsite-copy.sh`, host cron 4:45, packs that morning's pair, encrypts it with the
  site's login key and pushes it to a private repo as its own one-commit branch
  `board-copy/YYYY-MM-DD`; seven days and the first copy of each month stay. The repo's name is in
  `~/.config/exec-fn/board-copy-repo` on the server. Restore steps are at the top of the script; a
  copy opens with the login key of its own day, so keep the old key when you change it.
- **The run can be repeated the same day**: the second one appends the log to the day's
  `activity_log_YYYYMMDD.json` (`_rotate_activity_log`). A rename there would replace the day's
  entries, which Exec's 7-day list of finished cards reads.
- **`gcal_import` dies a week after every grant** while the Google OAuth app's publishing status is *Testing*: Google expires its refresh tokens after 7 days, so the step answers `invalid_grant`. Seen: granted 2026-10-31/11-01, worked through 11-07, failed every morning from 11-08. `/api/gcal/auth` re-grants for one more week; the lasting fix is owner-side (Cloud Console → OAuth consent screen → *In production*, then re-grant). The morning error's fix link says both (`_morning_error_fix`).
- **An event already on the board is not imported again**: same `gcal_id`, or same title on the
  same day (since 2026-12-28). Each date of a series has its own id, and a repeating card makes its
  own next one, so the id alone let the import add a second card beside it.
- **Which calendars are read is not in the repo** (2026-12-08): the calendar ids are private, so
  `gcal.py` reads them from `calendars.json` in the `gcal-auth` volume
  (`/root/.config/gcal/`, beside `token.json`). Shape:
  `{"calendars": ["<id>", ...]}`.
  A missing or broken file falls back to the signed-in account's own calendar (`primary`),
  so the import still runs but reads less: recreate the file from the calendar
  settings pages. Pinned by `tests/test_gcal_config.py`.
- **A calendar that cannot be read is reported** (2026-12-28) as `errors.gcal_import`, by its place
  in that list. The others still come in, so before this nothing showed that its events were
  missing.
- **`host_cron` step** (`cron_health.overnight_failures`, 2026-12-01): scans YESTERDAY's host-job
  logs (`<day>__{graphify,security,ccprobe,tarotvoice}.log` in `helpers.cron_log_dirs()`) for each
  job's own fault lines (`MARKERS`) and reports one line per job as `errors.host_cron`, so it
  reaches the Exec chat. Why: graphify logged FAILED for four nights (and "within 10%" for a week
  before) with /graph stale and nobody saw it. Backtest on the real logs flags 11-20, 11-22, 11-26,
  11-27, 11-30. A new host job or a new failure string adds a `MARKERS` entry.
- **Sidecar thread**: the panel's thread lives in the cc sidecar (§7f), not `chat.json`, so deleting `chat.json` alone left the panel on yesterday's conversation. The route calls `cc_client.new_conversation()` after `build_morning()`; the sidecar archives before dropping its pointer and refuses (500) if the archive fails, surfacing as `errors.cc_new`.
- **Errors are posted, not buried**: any entry in `errors`, or a crash of `build_morning()`, goes through `routes_morning._post_morning_errors` — a `monitor` message in the fresh `chat.json` plus a `{comment}` push (panel replays it, Discord DMs it). A clean morning posts nothing. The route also pushes `{cards_changed}`.
- **Open pages reload** (2026-11-01): the server side reset fine, but a tab left open overnight
  kept yesterday's Exec transcript in its DOM. The route ends by writing `data/nightly.json`
  `{at}`; public `GET /api/nightly` returns it. `web/nightly-reload.js`, appended to every
  `_build_nav` page (owner + guest), records the stamp at load, re-asks on `visibilitychange` and
  every 5 min, and reloads when it moves — deferred while a field has focus, a card dialog is
  open, or a message or note is typed and not sent (`unsaved()`). A crashed morning writes no
  stamp, so nothing reloads. Pages without the nav (`/spire`, `/nightfall`, landing, `/recruiter`,
  `/graph`) don't carry it.
- **Roll/layout block** runs under `_RD_LOCK`: first `_archive_passed_no_rollover` — every rd/hq `no_rollover` card whose day (`scheduled_day`, else the due date) is before today goes to archives ON that day, nudge resolved, recurring ones revived via `recurring_clone`; logged `source=morning` + `actor=morning`, which the monitor skips. Before 2026-11-10 such a card sat in hq outside the visible week, /hq's `consult_oracle` re-dayed it (a rollover after all) and a hand archive recorded the wrong day; `consult_oracle` now leaves a passed `no_rollover` card alone. Then `_roll_and_schedule` (past `scheduled_day` on rd/hq cards -> today, except `no_rollover`; dated rd cards inside the window -> hq via `schedule_to_day`, a past-due `no_rollover` card is left alone), restack of carryover + unpositioned today cards, `layout_day` from `AUTOSTACK_ANCHOR` (10:00), then `nudge_deadlines.morning_reconcile`.

### rd.json concurrency — `helpers._RD_LOCK`

rd.json writers run on genuinely parallel OS threads: the nudge loop's scans (`asyncio.to_thread`), chat-tool dispatch (`to_thread`), sync-`def` routes on Starlette's thread pool (gcal import), and the event loop (`PATCH /api/rd`). Three guards in `helpers.py`:

- **`_RD_LOCK`** (`threading.RLock`): every read-modify-write holds it around the WHOLE load→mutate→save (`with _RD_LOCK:`). LLM/network calls are NEVER made under it — release, call the model, re-lock + reload + apply (`_fire_nudge`, `_build_graph`, `_run_triage`, `api_rd_recalc`, `_tool_decompose_task`, `import_gcal_cards`). **Any new rd.json writer follows this.**
- **`_load_rd()` returns a private object**: it parses the file on every call. The `_load_json`
  mtime cache holds one shared object, and copying that cost about 3 times as much as a parse.
- **`_save_rd()` writes compact JSON** (no indentation), and `GET /api/rd` sends the file's bytes
  as they are. On the 552-card board (2026-12-22, busy box, medians of 5 paired runs): load
  54 ms to 18 ms, save 73 ms to 11 ms, `GET /api/rd` with gzip 160 ms to 22 ms.
- **`_save_rd()` is an atomic tmp+rename** and **pops rd.json out of the `_load_json` mtime cache** (1ms mtime granularity: a save in the same millisecond as the read that seeded the cache would serve the stale pre-save board).

Single-process invariant: uvicorn runs ONE worker (`--reload`), so a process-wide lock suffices;
nothing outside the container writes rd.json. Read-only loads (`monitor`, `get_week_data`, scans)
skip the lock — a private object + atomic replace make that safe.

**`activity_log.json` has its own lock, `helpers._LOG_LOCK`**, held around the append and the
morning rotation. Every reader goes through `read_activity_log()`: a damaged file is renamed to
`activity_log.json.unreadable-<timestamp>` (kept, never deleted) and reads as empty, so it cannot
stop the morning run or fail a board save. Pinned by `tests/test_activity_log.py`. The
saved tarot readings and the /mtg sessions do the same (since 2026-12-31).

### 3b. scheduler.py — the time model

All `dir_start_min` / `scheduled_day` logic lives here. Window = `SCHED_WINDOW_DAYS = 6` (today + 6 = 7-day span).

![schedule_to_day decision flow](../arch/03-scheduler.svg)

- **`schedule_to_day`** is the one rd→hq promoter (no I/O, mutates the card). Beyond the window: stays in `rd` with `due_date` only (`scheduled_day` cleared) — unless `clamp_to_window=True` (a manual move into `hq` via `PATCH /api/rd`), which clamps to the last window day. An overdue target clamps to today. `dir_start_min` is set only when the target is today; any other day clears it.
- **Callers**: morning `_roll_and_schedule`; exec chat tools (`create_card` / `schedule_card` /
  reschedule → `exec_tools.run_tool` → `chat_tools._handle_tool` → `card_schedule.apply_schedule`);
  `POST /api/rd/{id}/schedule` (`card_schedule.drop_on_day`); `PATCH /api/rd`
  (`rd_patch_schedule.apply_patch_schedule`: a card moved into the `hq` column, with
  `clamp_to_window=True`). `PATCH /api/hq` (`hq.bulk_update_scheduled_days`) does NOT call it: it
  sets `scheduled_day` directly (then `adopt_due`), and for today takes `timed_start_min` or
  `place_card_today`.
- **A scheduled card has NO due date** (owner rule, 2026-11-28: a due date is only for unscheduled
  things; once scheduled, a card loses its due date and gains a scheduled date). `adopt_due` runs
  wherever `scheduled_day` is set (`schedule_to_day`, `PATCH /api/hq`, reminder dates in
  `apply_patch_schedule`, and a final pass over every live card in `PATCH /api/rd`): the due date is
  dropped and its clock time moves to **`scheduled_time`** (`"HH:MM"`). Leaving the week beyond the
  window reverses it (`unschedule_due`: the day + time become the due date again); unscheduling to
  the backlog leaves no date at all. **`event_clock`** is the one reader of a card's event time
  (scheduled_time on a scheduled card, a timed due_date otherwise), used by `timed_start_min` and
  `nudge_deadlines.card_deadline`. Repeats step from the scheduled day when there is no due date and
  carry the time onto the clone's due date (`helpers.recurring_clone`), except a birthday or holiday
  (`scheduler.YEARLY`): it keeps its real date in `recur_from` and steps from that, because the
  morning run moves a missed one to today and next year's date moved along. Books are dated but the
  morning run never schedules them (they lost the date). The card dialog's date field
  shows the due date or, failing that, the scheduled day; an edit is sent as `due_date` and the
  PATCH moves the scheduled day to it. A card still holding both (none live after the 2026-11-28
  migration) shows its date red with `!` on /rd when the due date is earlier.
- **`dir_start_min`**: minutes from midnight, the card BLOCK's start (= prep start) for a card scheduled today. Block = `[dir_start_min, +estimated_time]`; the event block is its final `work` minutes. A clock time (`event_clock`) pins it: `dir_start_min = event_time - prep` (`timed_start_min`), so prep finishes at the event time. Timeless cards stack forward (`place_card_today`: next free slot >= now, snapped to 15 min, after the last placed card; morning `layout_day` from 10:00). An explicit `dir_start_min` argument wins.
- **Dragging the master block** (hq today column, `saveStartTime` in `web/hq-save.js`) retimes
  `scheduled_time` (or a timed due date) to `block_start + prep`, keeping the day; cards with no
  clock time just move. Between-column drags (`/api/hq`) set `scheduled_day`, which drops a due date
  (`adopt_due`).
- **`prep_time`**: of `estimated_time`, the decomposed **prep** minutes; `work = estimated_time - prep_time` is the atomic **event** (class, concert, appointment) — **only when `prep_time > 0`**. With `prep_time = 0` the whole time is decomposed and `ensure_event_block` (`nudge_deadlines.py`) adds no event node. Auto-filled at creation (exec `create_card`, `_card_brief`); edited as `cd-prep` + `cd-dur` in the card dialog (`fmtDuration` `35m`/`6h`, `parseDuration` also accepts `90`, `1h30m`); "recalculate" rebuilds the graph to that split. null for reminders.

History: [ARCHAEOLOGY.md §3](../archaeology/03-morning-pipeline.md#3-morning-pipeline--scheduling).
