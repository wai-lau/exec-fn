---
paths:
  - "api/**"
---

# API: cards, the nudge loop, the morning pipeline

Loads when a file under `api/` is touched. Every route, one line each:
`docs/reference/api-endpoints.md`. Exec chat, monitor and Discord: `exec.md`; tarot:
`tarot.md`. Design detail: ARCHITECTURE.md and `docs/architecture/`.

## rd.json card schema

```json
{
  "id": "card-<timestamp>",
  "title": "...",
  "column": "rd|hq|archives|exile",
  "category": "Interfacing|Hobby|Social|Self",
  "size": "wisp|idea|plan|commitment",
  "due_date": "YYYY-MM-DD or YYYY-MM-DDTHH:MM",
  "estimated_time": 30,
  "prep_time": 0,
  "notes": "...",
  "is_reminder": false,
  "is_book": false,
  "no_rollover": false,
  "recur_type": null,
  "scheduled_day": null,
  "scheduled_time": null,
  "dir_start_min": null
}
```

- `recur_type`: null | "week" | "bi-week" | "month" | "holiday" | "birthday"
- `scheduled_day`: ISO date — which day the card is planned for (HQ). **A scheduled card has no
  `due_date`**: setting `scheduled_day` drops it and moves its clock to `scheduled_time` (`"HH:MM"`)
  (`scheduler.adopt_due`; the event time is read by `scheduler.event_clock`). **ARCHITECTURE.md
  §3b**.
- `dir_start_min`: minutes from midnight — the card block's start (= prep start) for a card
  scheduled today. Timed due → pinned at `event_time - prep` (`scheduler.timed_start_min`); timeless
  cards stack from 10 AM. All scheduling lives in `scheduler.py`. **ARCHITECTURE.md §3b**.
- `size`: **importance** (low→high) `wisp | idea | plan | commitment` — a manual rating, NOT derived
  from time (estimated_time holds duration; no size→duration mapping). Drives card-fill intensity.
  Default `idea`.
- `estimated_time`: TOTAL minutes (prep + event) — the timeline block length read by scheduler +
  nudge.
- `prep_time`: of `estimated_time`, the decomposed **prep** minutes; the remainder (`work`) is the
  atomic **event** — but only when `prep_time > 0`. With `prep_time = 0` the whole time is
  decomposed and there is no event block. Edited as `cd-prep` + `cd-dur` in the card dialog.
  **ARCHITECTURE.md §3b**.

**The card dialog NEVER scrolls itself** (`web/card-dialog.js`): `.cd-body` is the only scroller,
actions are a pinned footer; size to `dvh` (check 430x700 too), pad by `--nav-h`, hide the exec
bubble while open; scrollbars silver. Its CSS is a JS template literal — **no backticks in its
comments**. **ARCHITECTURE.md §20i**.
- `is_reminder`: true = calendar alert only, shown in reminders bar on R&D. Where one DOES render as
  a card (i.e. on `/hq`), `cardStyle` forces **wisp** regardless of `size` — a reminder is a note
  that a day exists, not work. This also catches gcal-imported reminders with `size: null`, which
  fell past every branch to the `else` and rendered as full commitment cards, the loudest thing on
  the board
- `is_book`: true = ongoing read — shown in books bar on HQ, hidden from rd/hq columns in R&D, never
  scheduled/decomposed (checkbox in card dialog, like `is_reminder`)
- `no_rollover`: true = a fixed occurrence that does NOT carry forward if its day passes (concert,
  flight, show, scheduled call) — the morning pipeline ARCHIVES it once its day has passed instead
  of rolling it to today. Default false (tasks roll forward until done). The **"no-rollover"**
  checkbox in the card dialog (renamed from the old "event" flag, field `is_event`, migrated on load
  by `helpers._migrate_cards`). Affects rollover ONLY — not scheduling or decomposition.

**Recurring card revival**: when a card with `recur_type` is archived, a clone is auto-created in
`rd` with reset `scheduled_day` and `due_date` advanced via `_next_recurrence()`. The clone's
`nudge` state and `dir_start_min` are stripped — each occurrence starts its own loop. In a month
without its day the clone keeps `recur_day` (the 31st, waiting on Feb 28th) and goes back to it.
A birthday or holiday steps from its own date, `recur_from` (kept by `adopt_due` and the morning
roll), not from the day it was seen on. **ARCHITECTURE.md §3b**.

**rd.json concurrency**: every read-modify-write holds `helpers._RD_LOCK` around the WHOLE
load→mutate→save, never across an LLM/network call; `_load_rd()` returns a private object,
`_save_rd()` is atomic and evicts the mtime cache. **Any new rd.json writer must follow this.**
**ARCHITECTURE.md §3**. The activity log has its own lock; read it with
`helpers.read_activity_log()`, which sets a damaged file aside.

**`card["nudge"]`** (lazy; absent on most cards): loop state — `stage`, `graph` (a **strict linear
chain**, never parallel — `_linearize_chain`; the event block `is_event_start` is the terminal sink
when `work > 0`), `active_node`, timing fields, `consequences`, `version`. Full field list:
**ARCHITECTURE.md §15**.

---

## Nudge loop (`nudge.py` + `nudge_deadlines.py` + `nudge_loop.py`)

Executive-function scaffolding: every card = decomposed **prep** steps + (when `work > 0`) one
atomic **event block**. The prep back-schedules to finish at the event anchor; a nudge fires **once
at the start of each step**; no reply leaves that step `awaiting_reply` in silence; the frontier
moves only when Wai acts; due dates are protected behind the consequences conversation.

- **Trigger**: an in-process asyncio loop (`_run_nudge_loop` in `nudge_loop.py`, lifespan-started
  from `main.py`, 30s tick). **No cron, no rebuild** — state lives on the cards in `rd.json`, so
  `--reload` restarts just re-arm. `POST /api/nudge/tick` = manual tick.
- **Eligibility** (`_eligible`): `decomposable()` (hq, not reminder/book) AND `scheduled_day ==
  today`. No-Rollover cards are NOT excluded.
- **Everything in hq has a plan**: each tick, hq cards missing a graph get a silent decompose
  (`_build_graph`, no nudge sent). **The breakdown is a strict linear chain — never parallel**
  (`_linearize_chain` discards any branching). A card with `prep_time = 0` is fully decomposed with
  no event block. Editable in the card dialog (`web/card-graph.js`); **breakdown** / **recalculate**
  both POST `/api/rd/{id}/recalc`.
- **One nudge per step — no stall re-peel.** A step nudges exactly once, at its start
  (`_due_nudge`). Silence changes nothing; `advance_chunk` re-arms `next_nudge_at` one stall window
  out (`window_for` = `clamp(estimate × 2.6, 45, 240)` min), and any reply to Exec (panel, chat,
  Discord) re-arms the same step via `clear_awaiting_focused`. `window_deadline` and
  `redecompose_count`/`redecompose_at` are **vestigial**: nothing sets them to a real value.
- **A nudge ASKS whether the step is done; it never asserts that it isn't.** The loop has NO
  completion data — a fire means only that the step's slot arrived, and Wai routinely does a step
  without marking it. Saying it isn't done can blame her for a step she finished. **Asking is not
  softening — the question is the weapon.** Time-critical steps ask READINESS, not completion. A
  bare "yes"/"not yet" is an answer, so `chat._active_nudge_block` must not read it as pushback into
  the consequences conversation.
- **A nudge's answers are TAPPABLE** (`web/exec-choices.js`): a final line `[A | B | C]` becomes
  buttons — on any Exec reply, not just nudges (needs a `|`, tolerates emphasis). A card question
  may carry `card=<id>` as a cell: the one place Exec prints a raw id, stripped before render/speech
  (`discord_bot.strip_card_cell` on Discord). **Every open question stays tappable** (never wipe
  rows); a tap sends `[answering: "<question>" card=<id>] <answer>`. Tapping must not close the
  panel — click-outside is decided in the **capture** phase; `#exec-term` bottom padding guards the
  `[x]`. **ARCHITECTURE.md §15e-bis**.
- **`archive`/`exile` are CARD ACTIONS**, appended by the client to any row that knows its card:
  they PATCH `{id, column}` directly, no model turn. Labelled `archive`, not `done` — beside a
  step's answers `done` read as "step done" (2026-10-14). Monitor comments carry no card, so no
  actions. **ARCHITECTURE.md §15e-bis**.
- **Due-date protection**: `schedule_card` and the calendar drop refuse to defer an active-nudge
  card until `record_consequences` stores an answer; `reschedule_after_consequences` is the intended
  later-day path. **ARCHITECTURE.md §15f**.
- **Morning (4:30)**: `morning_reconcile()` re-anchors placed-today cards and disarms others to
  `idle`; never leaves a past-dated `next_nudge_at`.
- **Lateness recalibration** (`recalibration.py`) is built but **GATED OFF** (`ENABLED = False`) and
  its telemetry is **dormant** — the manual "late" button that set `completed_late` was removed
  2026-06-29 and was its only producer. Flip `ENABLED` on only after re-wiring a late source and
  accruing a sample.

Loop internals, the breakdown UI, the tone rules and the recalibration design: **ARCHITECTURE.md
§15** (history: **ARCHAEOLOGY.md §15**).

---

## Morning pipeline (`POST /api/morning`) — 4:30 AM ET

1. **Backup**: gzip `rd.json` + `profile.json` to `data/backups/` (30 days kept), then read today's
   `activity_log.json`
2. **Retrospective** — extract durable facts only (preferences, relationships, recurring habits)
   from the day's activity, append to `profile.json`. Never writes time-bound, event-specific, or
   task-status entries.
3. **Recalibrate** — fold the day's completions into per-category lateness factors
   (`recalibration.recalibrate`); read before the log is archived.
4. **Purge** — remove time-specific expired notes from `profile.json`
5. **GCal import** — pull calendar events 14 days ahead as cards, then `prune_cron`: drop
   `data/cron` logs older than 30 days, then `purge_done_todos`: drop the checked-off Exec notes
6. Archive `activity_log.json` → `activity_log_YYYYMMDD.json`, reset to `[]` (year included so
   archives don't collide/overwrite across years; `/api/debug/logs` globs
   `activity_log_[0-9]*.json`, matching both the new 8-digit and legacy `MMDD` names). A second run
   the same day appends to that archive
7. Auto-archive rd/hq `no_rollover` cards whose day has passed (on that day; recurring ones revive —
   **ARCHITECTURE.md §3a**), roll past-dated `scheduled_day` on the other rd/hq cards forward to
   today, auto-promote rd cards with a `due_date` inside the 7-day window to hq (rd->hq via
   `schedule_to_day`), then `scheduler.layout_day()` autostacks carryover + unpinned timeless today
   cards from 10 AM while pinning timed cards at `event_time - prep` (preserves cards already placed
   for today), then `nudge.morning_reconcile()` re-anchors nudge state to the fresh layout
8. Clear `chat.json`, then (in the route, `routes_morning.api_morning`) end the Exec panel's sidecar
   thread via `cc_client.new_conversation()` — archives first; a failure lands in `errors.cc_new`.
   Any morning error (or a crash) is also posted to the Exec chat as a monitor message
   (`_post_morning_errors`)
8b. Stamp `data/nightly.json` → every open nav page reloads (`GET /api/nightly`,
    `web/nightly-reload.js`). **ARCHITECTURE.md §3a**
9. Dedupe `profile.json` notes
