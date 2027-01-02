---
paths:
  - "api/chat*.py"
  - "api/exec*.py"
  - "api/monitor*.py"
  - "api/discord_bot.py"
  - "api/cc_*.py"
  - "api/routes_cc.py"
  - "api/routes_chat.py"
  - "api/routes_exec.py"
  - "api/nudge_llm.py"
  - "web/exec-*"
  - "claude-box/*"
---

# Exec: chat tools, the monitor, the Discord bridge

Loads when an Exec chat, monitor or Discord file is touched. Routes:
`docs/reference/api-endpoints.md`. Design detail: ARCHITECTURE.md and `docs/architecture/`.

## Exec's voice: no style plugin touches it

Exec talks as GLaDOS (`EXEC_VOICE` and its `HABITS`, `api/exec_persona.py`; nudges, comments and
chat share it, **ARCHITECTURE.md §16**). No Claude
style plugin may shape that (owner rule, 2026-12-30), because it makes the style worse:

- **When you edit Exec's prompt or lines**, do not run humanizer, i-have-adhd or caveman over them,
  and do not carry their rules in: the dashes, the short verdicts and the contempt are the voice.
- **Live**, the sidecar loads no plugin, output style or settings file (`settingSources: []`,
  held by `claude-box/style.test.mjs` and the probe, `claude-box/ARCHITECTURE.md` S-9).
  Nudges, comments and Discord call the API directly, where plugins do not exist.

## Exec chat tools (bubble overlay)

Bound in `chat_tools._TOOL_HANDLERS`; schemas in `chat._chat_tools()`. Exec sees every rd + hq card
and the archives/exile moves of the last 7 days (`exec_board.py`, **ARCHITECTURE.md §7e**).

**The Exec panel runs on the /cc sidecar**: it posts Wai's words to
`/api/cc/query` and replays `/api/cc/exec-history` (the /cc thread + chat.json's nudges/comments by
time) — one conversation behind both doors; the SDK keeps real tool calls in the thread, so no
two-pass guard there. **ARCHITECTURE.md §7f**. The Pi away from
home uses `/api/cc/away/*`: limited turns.

**Every Discord Exec turn is TWO PASSES** (`api/chat_passes.py`): **ACT** (tools on, its text
DISCARDED, tool rounds until it stops) then **REPLY** (`tool_choice: none`, streamed, reports only
what the tool results show). A reply that finds a requested action missing answers `[redo: …]`
instead — never shown, sent back to the act pass as an `[auto-check, not from Wai]` note (stripped
before save), at most 2 times. Why: history is flattened without tool calls, so a single pass
learned to SAY "Added X" without calling anything (2026-09-24, two hang-out cards that never
existed, with an invented card id). Cost: ~9s to first text on an action turn vs ~2s on a question.
**ARCHITECTURE.md §5**.

- `create_card`: Add card. Default column `rd`; pass `column="hq"` for today. If `due_date` given,
  runs `card_schedule.apply_schedule` → `scheduler.schedule_to_day()` (rd→hq on due day if in
  window, overdue clamped to today; `dir_start_min` for today).
- `archive_card`: Mark a card DONE (column `archives`) — the chat-side twin of the card dialog's
  archive button. Only on Wai's word that the task is finished, never on Exec's own read of the
  board and never just because the last breakdown step was marked done. PRESERVES `scheduled_day`
  (the record of the day the work happened), resolves the card's nudge block, and revives a
  recurring card's next occurrence via `helpers.recurring_clone` — the same helper `PATCH /api/rd`
  uses, so both archive paths clone identically.
- `exile_card`: Move card to exile column (drop / won't-do). Clears `scheduled_day`.
- `update_card`: Edit title/category/size (importance)/estimated_time/prep_time/notes/is_book; a
  `notes` that lacks a line the card has is refused, unless `replace_notes`
  (`is_reminder`/`no_rollover` are not in its schema — set them on `create_card`). Size is a manual
  importance rating — not derived from estimated_time. `estimated_time` is total (prep+event);
  `prep_time` is the decomposed prep slice (`estimated_time - prep_time` = the atomic event).
- `schedule_card`: Set or clear `scheduled_day` via `scheduler.schedule_to_day()`. Beyond 7-day
  window → sets `due_date` only and parks in rd; inside window → moves to hq with `scheduled_day`
  (overdue target clamped to today). Target = today → a timed due_date pins `dir_start_min =
  event_time - prep` (`scheduler.timed_start_min`), else stacks via `scheduler.place_card_today()`
  (explicit `dir_start_min` overrides); other days clear it.
- `update_context`: add/remove/replace a fact in `profile.json`; `match` must name ONE note, else
  nothing changes and the error lists them (`small_stores.py`).
- `decompose_task`: Build/rebuild the card's **prep** breakdown (`card["nudge"]["graph"]`) and pick
  the first chunk; the atomic event block is appended automatically. Optional `feedback` rebuilds
  from the existing breakdown. Not for reminders/books (No-Rollover cards CAN decompose).
- `advance_chunk`: Mark the current step done, surface the next open node; all done →
  `stage=resolved` (never archives — Wai archives).
- `record_consequences`: Store Wai's answer to "what happens if this doesn't get done?" — the gate
  for any deferral of an active-nudge card.
- `reschedule_after_consequences`: The intended path that moves an active-nudge card later (once an
  answer is recorded, `schedule_card` and the calendar drop may too —
  `card_schedule.nudge_resched_blocked`). Hard-fails without a recorded consequences answer. Resets
  loop timing, keeps graph + metrics.


## Exec monitor

`monitor.py` produces unsolicited comments after significant card activity, in Exec's GLaDOS voice
(`EXEC_VOICE`, shared with chat) — backhanded observations, not warm encouragement. **Significant**
= a move to archives/exile, a book-card update, or a completed decompose sub-step (a timeline
tap-done in the hq today column, where `_log_entries_for_patch` emits an `advanced` entry on any
nudge node's `done` false→true transition). **Never Exec's own changes**: entries logged inside an
Exec tool call carry `actor: "exec"` (`helpers.LOG_ACTOR`, set by `exec_tools.run_tool`) and are
skipped — its reply already said it (2026-09-29). Not `source`: the panel's archive/exile taps log
`source=Exec` and still count. **ARCHITECTURE.md §16**. An `advanced` entry is re-validated at fire
time (`_drop_undone_advanced`), so a step marked done then unmarked earns no comment.

`schedule_monitor()` runs a 60s trailing debounce (called from `PATCH /api/rd`); `POST
/api/monitor/flush` bypasses it. The already-commented boundary is the last log entry's `ts` at
process start (`_init_monitor_ts`), compared strictly (`>`) so a `--reload` never re-comments.
Subscribers get `{thinking}`/`{comment}` over `/api/monitor/stream`; the comment is written to
`chat.json` as `role=monitor`.

**`chat.json` is ONE chronological stream sorted by `ts`** (`chat_store.py`). Both send paths run
history through `sanitize_history_for_api` — an orphaned `tool_use` 400s the API; keyless messages
inherit the preceding `ts`. **ARCHITECTURE.md §16**.

Trigger rules, the recurring-card `revived` handling, and the orphan bug's two fixes:
**ARCHITECTURE.md §16** (history: **ARCHAEOLOGY.md §16**).

---

## Discord bridge (`discord_bot.py`)

Reaches Wai's phone when away from the computer — a `discord.py` bot run as a lifespan asyncio task
(`_run_discord_bot`, spawned in `main.py` beside `_run_nudge_loop`). **Disabled (clean no-op) unless
`DISCORD_BOT_TOKEN` + `DISCORD_USER_ID` are set in `.env`** — so dev/tests without the token (and
without `discord.py` installed) import fine: `import discord` is deferred *inside*
`_run_discord_bot`, never at module top.

- **Outbound** — the bot appends its own `asyncio.Queue` to `monitor_sse._monitor_subscribers` (the
  same fan-out an SSE client subscribes to), drains `{comment}` payloads, and DMs them. Nudge fires
  AND monitor comments both push `{comment}` through that one channel, so a single drain catches
  both; `{thinking}` events are ignored. **No edits to the nudge/monitor call sites.**
- **Inbound** — `on_message` from the owner's user-id, in a DM only, runs `exec_reply()`: loads the
  shared `chat.json` history, runs the same TWO-PASS turn (`chat_passes.run_turn`, collected not
  streamed; see Exec chat tools above) with the same `_build_chat_system_prompt` + `_chat_tools`
  (full parity — can create/schedule/decompose cards), persists via `_save_chat`, and replies in the
  DM. So the phone and the web bubble are one conversation. Sync helpers go through
  `asyncio.to_thread`; replies are chunked to Discord's 2000-char cap.

`--reload` cancels the lifespan on every `.py` edit → the gateway re-identifies (Discord rate-limits
identify), but that churn only happens during active dev = when Wai is at the computer = when phone
push is moot; steady-state prod has no edits and the bot stays connected. Adding the dep means **one
rebuild** (`docker compose up -d --build`). Bot setup is owner-side: create the app + bot at
discord.com/developers (enable the **Message Content** intent), add it to a server you share, copy
the bot token + your user-id into `.env`.
