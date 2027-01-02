## 16. The Exec monitor (`monitor.py`)

Unsolicited comments after significant card activity, in Exec's GLaDOS voice (`EXEC_VOICE`, shared with chat) — backhanded observations, not encouragement. Model `claude-opus-4-8`, `max_tokens 200`.

**The voice** (`api/exec_persona.py`, one text for chat, nudges and comments) ends its VOICE part
with `HABITS`: GLaDOS's turns of phrase from both games, written as habits (owner rule, 2027-01-02),
and `GAME_THINGS`: names, things and short known lines from them, as flavour on the topic and never
in place of the content (same rule). One, at most two in a message, none when Wai is stuck, and
never on a time, a date or an instruction. A model left to choose takes the same one each time (8 of
10 nudges and comments opened with "Well.") or hardly any (chat), so `pick_habit()` picks by chance
and names one in the part of the prompt that changes anyway: of five messages two get a habit, two a
game thing and one nothing, never the same twice running; a nudge draws only from the ones that fit
30 words and a closing question. A nudge and a comment have no conversation to look back on, so
`said_lately()` shows them the last three things Exec said. Tried and dropped: "the file says it"
for nudges, which made up a log; "praise, then the measure", which made up counts and hours (so the
habits now forbid both). Pinned in `tests/test_exec_persona.py`.

**Too nice** (owner rule, 2027-01-02): now and then one line is truly kind, and Exec blames it on
what is left of Caroline and deletes her. `pick_habit()` gives that (`TOO_NICE`) to one comment or
chat turn in ten, at the earliest six days after the last (`data/exec_caroline.json`, the day it was
offered). Never to a nudge, which has no room for it; the text leaves it out when Wai is stuck.

**Exec's own changes never trigger a comment.** `exec_tools.run_tool` runs the handler through `_as_exec`, which sets the `helpers.LOG_ACTOR` contextvar (`"exec"`) INSIDE the worker thread (cannot leak across requests); `_append_rd_log_batch` copies it onto each entry as `actor: "exec"`. `_by_exec` is checked by `_is_commentable`, `_entry_is_significant` and `generate_encouragement`. The marker is `actor`, NOT `source`: the panel's archive/exile taps PATCH `/api/rd?source=Exec` and still earn a comment. Pinned by `tests/test_monitor_actor.py`.

### 16a. What counts as significant

A move to archives/exile (`to_col`), a book-card update (`updated` + `is_book`), or an `advanced` entry (completed sub-step). Reminders never. A sub-step completes two ways:
1. `advance_chunk` chat tool (`chat_tools._tool_advance_chunk` logs it; reached via `exec_tools.run_tool`) — `actor=exec`, so it does NOT comment.
2. **Timeline tap-done** in the hq today column: `persistLayout` PATCHes the card, and `routes_api._advanced_entries` (via `_log_entries_for_patch`) emits `advanced` (with `id` + `node_id`) on a node's `done` false->true — independent of the card-level diff.

`advanced` is **re-validated at fire time** (`_drop_undone_advanced` in `_recent_entries`): done-then-unmarked earns no comment.

### 16b. Timing

![Monitor trigger and 60s debounce](../arch/16-monitor-debounce.svg)

- `schedule_monitor()` = **trailing 60s debounce** (`_run_monitor(delay=60.0)`), called from `PATCH /api/rd` when any logged entry is significant. A new event cancels the pending task; a cancel mid-LLM pushes `{thinking:false}`.
- `POST /api/monitor/flush` (`flush_monitor`) bypasses the wait if a significant entry is newer than the watermark.
- **Watermark** `_monitor_last_comment_ts`: init = last activity-log entry's `ts` (`_init_monitor_ts`), compared strictly `>` so a `--reload` never re-comments. **Advanced only after the LLM call succeeds** (a 429/529 must not drop the batch).
- Context = profile.json + hq cards + books in progress + today's schedule (`_build_context`).
- **Recurring cards**: archiving logs a `revived` entry too; not significant alone but rides the same batch, `_entry_line` renders it as context and the system prompt tells the model to read it as normal recurrence — never resurrection/undeath/clerical error.
- Subscribers get `{thinking}` / `{comment}` on `/api/monitor/stream` SSE; the comment is written to `chat.json` as `role=monitor`. The same stream carries `{cards_changed:true}` on server-side `rd.json` rewrites (nudge fire/build/triage, `POST /api/rd/{id}/schedule`, the morning route, Discord and web exec tool rounds via `chat_passes` / `routes_exec`; NOT `PATCH /api/rd`, whose caller already has the data); `exec-bubble.js` relays it as a `window` `exec:cards-changed` event so open boards refetch.

### 16c. chat.json is ONE chronological stream

Persistence lives in **`chat_store.py`** (`get_chat`, `_save_chat`, `append_monitor_comment`, `sanitize_history_for_api`, `_msg_text_key`); `chat.py` keeps the prompt + tool builders. Every stored message carries a server `ts` (ISO-UTC) and the file is sorted by `ts`, so monitor comments and nudges interleave in time. `_save_chat` carries each conversation message's `ts` forward by index (convo only grows by append) and stamps new tail messages `now`; a keyless (structural) message inherits the preceding message's `ts` so the sort cannot split a tool turn. `append_monitor_comment` stamps and re-sorts.

Writes go through a temp file and a rename under `_CHAT_LOCK`. A damaged file is set aside as
`chat.json.unreadable-<timestamp>` and reads as an empty chat; a nudge that cannot be stored is
still pushed to the page. Pinned by `tests/test_chat_store.py`.

### 16d. The orphaned-`tool_use` 400

Before an Anthropic call, **both** send paths (`routes_chat.api_chat`, `discord_bot.exec_reply`) run history through `chat_store.sanitize_history_for_api`: text-only, role-alternating `{role, content:<string>}`; drops `ts` (API rejects unknown keys), all monitor lines, and every prior-turn `tool_use`/`tool_result`. The fresh, correctly paired tool round is appended after. **Stripping the tool blocks is load-bearing** — an orphaned `tool_use` 400s the API (`tool_use ids … without tool_result blocks immediately after`). (The web panel no longer uses this path since phase 3; Discord and legacy `/api/chat` do.)

That, and the order the stored chat keeps, are pinned by `tests/test_chat_history.py`.

History: [ARCHAEOLOGY.md §16](../archaeology/16-exec-monitor.md#16-the-exec-monitor).

---

