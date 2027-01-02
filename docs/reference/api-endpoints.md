# API endpoints

Every API route, one line each. Indexed from CLAUDE.md and
`.claude/rules/api.md`; design detail lives in ARCHITECTURE.md.

- POST `/api/morning`: retrospective, purge stale notes, archive activity_log, reset chat (4:30 AM
  cron)
- GET `/api/nightly`: **Public.** `{at}` of the last finished morning run (`null` before one); open
  pages reload when it moves.
- GET `/api/rd/log`: Today's activity log (last 20 entries)
- GET `/api/rd`: Returns rd.json; `?id=<card>` returns that card alone, in the same shape
- PATCH `/api/rd`: **Merge-by-id, NOT whole-array replace** (`helpers._merge_cards`): clients send
  only touched cards + fields; omitted fields (esp. server-owned `nudge`) are preserved. Runs
  schedule side-effects (`rd_patch_schedule.apply_patch_schedule`), recurring revival, monitor
  debounce. **ARCHITECTURE.md §20h**.
- POST `/api/rd/{card_id}/schedule`: Drop a card on a /rd calendar day (`{date}`); keeps an existing
  clock time; 409 if it would defer an active nudge. **ARCHITECTURE.md §8**.
- POST `/api/rd/{card_id}/recalc`: Owner-only. Rebuild/recalculate the card's nudge breakdown
  (card-dialog "breakdown"/"recalculate"). **ARCHITECTURE.md §15**.
- GET `/api/context`: Returns profile.json (alias of `/api/profile`)
- GET `/api/profile`: Returns profile.json
- PATCH `/api/context`: Change one long-term note (/debug). Body `{was:{date,note}, note}`; `note`
  null deletes it. Returns `{notes}`; 409 when `was` is no longer there. **ARCHITECTURE.md §3**.
- GET/POST/DELETE `/api/chat`: Legacy Exec chat (chat.json + two-pass SSE). The panel left it in
  phase 3; Discord inbound still uses the two-pass path until phase 4.
- GET `/api/cc/exec-history`: **Owner-only.** The panel's replay: `{messages:[{role
  user/assistant/monitor, text, ts, card_id?}], monitorTotal}` — the /cc thread + chat.json pushes,
  by time (`exec_panel.py`). **ARCHITECTURE.md §7f**.
- GET/POST `/api/status/notes`: **Owner-only.** Notes under each service on `/status`: GET
  `{notes:{key:{text,ts}}}` (also status.js's owner check); POST `{key, text}` sets one, empty text
  clears. **ARCHITECTURE.md §20j**.
- GET `/api/todos`: Scratch todo list (/rd `#rd-notes`) (`exec_todos.json`): `{items:[{id,text}]}`.
- POST `/api/todos`: Add a todo. Body `{text}` → appends `{id,text}`, returns the item. 400 on
  empty.
- PATCH `/api/todos/{id}`: Edit a todo. Body `{text?, done?}` → updates in place, returns the item.
  `done` is the checkbox: the item stays, struck through, until the 4:30 run drops it
  (`morning._purge_done_todos`); `done:false` unchecks. 400 on empty text or empty body, 404 on
  unknown id. Tap the item text on /rd to inline-edit (Enter/blur commits, Escape reverts).
- DELETE `/api/todos/{id}`: Delete a todo outright (the checkbox no longer calls it).
- GET `/api/monitor/stream`: SSE `{thinking}`/`{comment}`, plus `{cards_changed:true}` when the
  server rewrites `rd.json` (nudge loop, morning, an Exec tool call, a calendar drop — not `PATCH
  /api/rd`) (relayed as `exec:cards-changed`) so open boards refetch.
- POST `/api/monitor/flush`: Force-fire the monitor immediately if there is significant activity
  since the last comment (bypasses 60s debounce).
- POST `/api/nudge/tick`: Manual one-shot tick of the nudge loop (the in-process asyncio loop in
  `main.py` runs this every 30s; started from the FastAPI lifespan hook — no cron).
- GET `/api/gcal/auth`: Initiate Google Calendar OAuth
- GET `/api/gcal/callback`: Receive OAuth code, save token (public; constant-time state check)
- POST `/api/gcal/import_cards`: One-time import of GCal events as rd.json cards
- GET `/api/hq`: 7-day week data starting from `?start=YYYY-MM-DD` (defaults to logical-today):
  scheduled cards + unscheduled hq cards, and `next_nudge`, the time of Exec's next nudge (naive
  Eastern ISO, or null; the same whatever `start` is; ARCHITECTURE.md §15a)
- PATCH `/api/hq`: Bulk update `scheduled_day` and/or `order` on cards; logs `rescheduled` entries
  with `source=hq`. Cards unscheduled (null) drop back to `column=rd`.
- GET `/api/hq/log`: Activity log filtered by source=hq
- GET `/graph/boot.js`: Guest-gated. The /graph boot script split out of the inline JSON by
  `_externalise_boot` (**ARCHITECTURE.md §11g**).
- GET `/aspira`, `/aspira-sfx/{file}`: `/aspira` 301s to `/spire` (public); `/aspira-sfx/` =
  /spire's sound samples, guest tier, gitignored `data/aspira-sfx/`.
- GET/POST `/login`, `/guest`, `/guest-login`: Public. Owner login (`API_KEY`), guest Turnstile
  page, `/guest-login` → 302 `/guest`. **ARCHITECTURE.md §20a**.
- POST `/api/guest/token`: Owner. A guest token for the test suites (`?ttl=` seconds, default one
  day, at most 400 days). **ARCHITECTURE.md §20a**.
- POST `/api/parse_date`: Parse natural language date → ISO via LLM
- GET `/api/debug/logs`: All activity log files (today + archived), newest first
- GET `/api/debug/cron`: Every cron job's output, newest day first: `{days:[{day, jobs:[{job, bytes,
  text}]}]}`. Reads `YYYY-MM-DD__job.log` in `helpers.cron_log_dirs()`. A file over 20K is cut from
  the FRONT (the tail is what matters after an overnight failure); an unreadable one is skipped
  rather than 500ing the viewer.
- GET `/data/{filename}`: Serve file from /app/data/ (path-traversal guarded)
- GET `/api/ui/usage`: Public. Token reference counts, used alphas and usage sites across templates,
  web assets and all `api/*.py`; feeds `/UI`.
- GET `/api/mtg/log`: **Owner-only** (`protected`, defined in routes_views.py — NOT the guest
  `mtg_router`). All MTG session transcripts for the `/debug` viewer; returns every session unscoped
  and the store is shared across auth tiers (holds Wai's own /mtg chats), so guests must never reach
  it. Same rationale as `/api/tarot/readings`.
- GET `/api/mtg/rule/{number}`: Rule text for the hover/tap preview (`lookup_rule` by number, e.g.
  `724.1b`).
- POST `/api/mtg/chat`: mtg chat (tool-use over rules) SSE. In-process per-IP rate limit (20 req /
  60s), the shared guest total and the same history cap as `/api/tarot/chat`, all from
  `rate_limit.py`.
- GET `/api/tarot/spreads`: Spread layouts (position coords/labels)
- GET `/api/tarot/cards`: 78-card canonical list (id/name/image)
- POST `/api/tarot/draw`: Body `{spread_type, significator_id?}` → fresh draw with reversed flags.
  Significator removed from deck before draw. No server persistence — client stores in
  `localStorage`.
- POST `/api/tarot/chat`: Body `{messages, spread: {type, revealed, face_down_positions,
  significator?}}` → SSE stream. Server told only about revealed cards; face-down identities never
  leave the browser. In-process per-IP rate limit (20 req / 60s), and 120 messages an hour from
  all guests together, `/mtg` included (`rate_limit.guest_hour`; the owner is not counted); past
  either, a 429 whose `detail` the page shows as it is. Message history capped
  (`rate_limit.cap_messages`: last 60 messages, each clamped to 4000 chars in total, text blocks
  only) before the LLM call; spread fields over 64 chars are a 422.
- POST `/api/tarot/save`: Body `{id, closed, significator?, spread?, messages}` → replaces that
  reading's copy in `tarot_readings.json` (after every turn; Reset sends `closed:true`). Owner
  cookie only; guests no-op. **ARCHITECTURE.md §14f**.
- GET `/api/tarot/resume`: Owner's newest reading not closed by Reset (`{reading}`, null for guests)
  — restores a reading when the browser holds none. **ARCHITECTURE.md §14f**.
- GET `/api/tarot/readings`: Full-auth (`protected`, not guest tarot router) → `{readings: [...]}`
  from `tarot_readings.json`. Rendered in `/debug` tarot-readings section.
- GET `/api/tarot/opening`: One of the hour's pre-generated opening turns:
  `{clip:{id,text,dur,audio}}`, or `{clip:null}` when the hour has none (page then generates the
  opening live). `?hour=` is the CLIENT's hour, so a querent in another timezone opens on their own
  light; out-of-range wraps rather than 500ing.
- GET `/api/tarot/opening/{id}.wav`: That clip's rendered narration (16-bit 24kHz mono). `immutable`
  — the id is content-unique. The id shape `h<HH>-<8 hex>` is validated before it touches the
  filesystem, so it can safely be a path component.
- POST `/api/tarot/warm`: Load the TTS models now, while the querent reads the canned opening — the
  opening needs no synth but the reader's NEXT turn does, and under GPU mode `idle` models load on
  demand. Server-side 300s cooldown; rate-limited like the chat routes.
- GET `/api/gamesave/{slot}`: Nightfall save slot read. **Guest-or-full** (the game is
  guest-playable); slot names allowlisted (`VALID_SLOTS`). **Scoped per caller** — see below.
- GET `/api/gamesave`: Nightfall: the CALLER's saved slots (guest-or-full, same per-caller scope).
- POST `/api/gamesave/{slot}`: Nightfall save slot write (guest-or-full; atomic temp+rename; 400 on
  malformed body; **413 over 64KB**; 507 for a new guest once the guest folder holds 3,000 files).
- DELETE `/api/gamesave/{slot}`: Nightfall save slot delete (guest-or-full) — deletes the CALLER's
  own slot only.
- GET `/api/hosaka/voices`: Owner-only. Merges the `/v1/voices` lists of both TTS upstreams (home
  box and piper); an upstream that fails adds nothing.
- GET `/api/hosaka/health`: Guest-or-full. Probes both TTS upstreams → `{ok, home, piper}`, 503 when
  neither answers. Liveness = a real response (the reverse-tunnel port stays bound when the home
  server is down). `/hosaka` polls it to say what is offline. **ARCHITECTURE.md §4a**.
- GET/POST `/api/hosaka/mode`: **Owner-only.** GET → `homo`/`lomo`/`unavailable` (box emo/idle read
  lomo; dead TTS or unreachable box → `unavailable`; 90s grace after a switch). POST `{action:
  homo|lomo}` switches at once. **ARCHITECTURE.md §4b-ii**.
- GET `/api/hosaka/mode/stream`: **Owner-only** SSE: `{mode}` on every switch + a 15s poll of the
  real mode.
- WS `/ws/hosaka`: TTS audio proxy; closes 1008 without a `session`/`guest_session` cookie. **Every
  utterance is guaranteed a terminal frame** (synthesized error if upstream dies mid-utterance).
  **ARCHITECTURE.md §4d**.
- WS `/ws/hosaka/presence`: Presence count; same cookie gate; server broadcasts the TOTAL, each
  client subtracts its own socket.
- GET `/api/cc/health`: **Owner-only.** `{ok, busy, active, authed}`, or `{ok:false,
  unreachable:true}`.
- GET `/api/cc/sessions`: **Owner-only.** `{current, sessions:[{id,title,modified,bytes}]}` — past
  conversations for the `/list` picker, newest first, scoped to the sandbox's own `cwd`. Titles come
  from the `cc_titles.json` cache where one exists (read-only), else the SDK's summary. Unreachable
  degrades to an empty list.
- POST `/api/cc/resume`: **Owner-only.** Body `{sessionId}` → points the sidecar's session pointer
  at an existing conversation. Refuses anything that is not a uuid AND not one of this sandbox's
  sessions. Non-destructive: the pointer moves, the transcript replays.
- GET `/api/cc/title`: **Owner-only.** Rolling 3-6 word haiku title (`cc_title.rolling_title`,
  cached in `data/cc_titles.json`), generated on the subscription via the sidecar. Never raises.
- GET `/api/cc/limits`: **Owner-only.** `{ok, five_hour:{pct,resetsAt}, seven_day, seven_day_opus,
  credits, alts?, snoozeUntil?}` — the Exec panel status bar (row 2 of the terminal status line; its
  figures come from Wai's terminal status line itself, which writes `data/term_status.json` on each
  render, else from the sidecar; §7h): the subscription's usage windows, via the sidecar's `/limits`
  → `api.anthropic.com/api/oauth/usage` with cc-agent's OAuth token (which never leaves the
  sidecar). `{ok:false}` when logged out or unreachable, never an error: the bar omits what it
  cannot stand behind.
- GET `/api/cc/history`: **Owner-only.** `{sessionId, messages:[{role,text}]}` — the ongoing
  conversation, replayed on page load. Unreachable degrades to an empty thread, never an error: the
  page must still open and accept a message.
- POST `/api/cc/interrupt`: **Owner-only.** Stops the run in flight (sidecar `/interrupt`) → `{ok,
  stopped}`. Hanging up no longer stops one. **ARCHITECTURE.md §7k**.
- POST `/api/cc/warm`: **Owner-only.** The panel opened: the sidecar starts the next turn's process
  (claude-box S-16) → `{ok, warm}`.
- POST `/api/cc/new`: **Owner-only.** Ends the current conversation by dropping the sidecar's
  session pointer. Non-destructive — the previous transcript stays on disk.
- POST `/api/cc/query`: **Owner-only.** `{prompt, images?}` → SSE relayed verbatim from the sidecar:
  `text_delta` as words are written, then the whole block as `text`. 400 empty, 413 over limits.
  Failures arrive as an `error` FRAME, never raised.
- POST `/api/cc/away/query`, POST `/api/cc/away/warm`: **Owner-only.** The same two for a text typed
  on the Pi away from home: a limited turn (cards and web search only; `{prompt}` only, 403 with a
  picture or file), same frames. **ARCHITECTURE.md §7f, claude-box S-17**.
- GET `/api/exec/prompt`: **Sidecar token only.** Exec's static system prompt
  (`chat._CHAT_STATIC_PREFIX`) for the sidecar agent; the per-turn board rides in the user message
  as an `<exec-context>` block (`exec_context.wrap`, stripped from history by the sidecar).
  **ARCHITECTURE.md §7e**.
- GET `/api/exec/tools`: **Sidecar token only** (`x-cc-token` = `CC_SIDECAR_TOKEN`; admin/guest
  creds are refused). Exec's card-tool schemas, from `chat._chat_tools()`. `public` router, checked
  in-handler (`routes_exec.py`). **ARCHITECTURE.md §7c-bis**.
- POST `/api/exec/tool/{name}`: **Sidecar token only.** Runs one Exec card tool via
  `exec_tools.run_tool` (the same dispatcher the chat path uses) → `{result}`; pushes
  `{cards_changed}`.
- GET `/api/yt-dlp/state`: Guest-or-full. `{ok, message}`: can this visitor download now, and why
  not; a guest also gets `left`, the owner `guests` `{open, today, refused}`.
- POST `/api/yt-dlp/jobs` `{link, form: best|m4a}`, GET `…/jobs/{job}`, GET `…/jobs/{job}/file`:
  Guest-or-full, each caller's own jobs only. Errors are `{detail: {error, message}}`.
- POST `/api/yt-dlp/guests` `{open}`: **Owner-only.** The guests' switch. **ARCHITECTURE.md §20o**.
- GET `/api/printer/health`: Guest-or-full. `{ok:true}` 200 when the printer's SPA shell answers
  through the tunnel, `{ok:false}` 503 otherwise (printer off / home box asleep / tunnel down).
  `/printer` polls it to mount/unmount the SPA iframe (owner) or the camera (guest).
- GET `/api/printer/status`: Guest-or-full, **read-only**. Whitelisted machine state (`online`,
  `state`, `job_state`, `printing`, `layer`/`total_layers`, `progress`, `elapsed_s`/`total_s`,
  nozzle/bed/chamber temps) from the shared SDCP listener, which never sends the printer a frame. No
  `MainboardID`/`TaskId`/`Filename` — the page is public.
- ANY `/printer/{path}`: **Owner-only** reverse proxy to the printer's `:80`, HTML/JS rewritten by
  `printer_proxy.py`; the session cookie never reaches the printer.
- GET `/printer/frame`: Guest-or-full. ONE camera JPEG newer than `?after=<seq>` (long-poll ≤5s; 204
  = ask again; seq in `X-Frame-Seq`) off the shared hub's guest sample (~10fps) — the guest view's
  pull loop, which cannot queue and so cannot lag. Same `public`-router + in-handler tier as
  `/printer/video`.
- GET `/printer/video`: Guest-or-full MJPEG relay (the owner SPA's `<img>`), on the `public` router
  with an in-handler tier check.
- WS `/ws/printer`: SDCP control-socket relay to the printer's `:3030/websocket` — the ONLY
  browser→printer channel, and it stays owner-only. Public route, but closes (1008) unless the FULL
  `session` cookie matches (no guest tier — it drives the machine); 1011 when the printer/tunnel is
  down (the SPA retries). Printer→browser text frames get their `VideoUrl` rewritten to
  `/printer/video`.
- GET/POST `/api/spire/ascendants`: Guest tier. TOP PLAYERS, /spire's shared board
  (`apps/spire/api/spire_board.py`, `data/spire_ascendants.json`): wins (the Ascendants, gold)
  ranked by lives, then any game past wave 10 by wave reached (`ranked`, top 500 returned, 10 rows
  shown). POST `{initials:"ABC", lives, team, won, wave}` - honour system (a client-side game cannot
  be proven): shape-checked, 6 posts/IP/hour. **Never trimmed, journal-backed**. The owner's own
  games from before 2026-10-14 are hidden from guests (`owner` flag, `OWNER_MARKS`); from that day
  on they show (`OWNER_SHOWN_FROM`). **apps/spire ARCHITECTURE.md**.
- POST / GET `/api/spire/perflog`: /spire SLOW LOGS (`apps/spire/api/spire_perflog.py`,
  `apps/spire/web/aspira-perflog.js`): POST guest tier, a session's frame + audio summary every 3
  min of play (30/IP/hour, 16KB); GET **owner-only**, the newest (`?n=`). Kept in
  `data/spire-perflog/` (survives deploys), capped at 400 files.
- GET `/api/noodle/{slug}`: Public. Poll window + voters (name, pub, slots). **apps/noodle
  ARCHITECTURE.md §21**.
- GET `/noodle/{slug}`, `/noodle/{slug}/results`: Public. The poll page / results view (HTML).
  **apps/noodle ARCHITECTURE.md §21**.
- POST `/api/noodle/{slug}/vote`: Public. Signed `{name, pub, slots, ts, sig}`; 403 wrong key/bad
  sig, 409 replay, 413 over 8KB.
- POST `/api/noodle/{slug}/ask`: Public, no name needed. `{text, dates, halves}` from the PAGE ->
  Haiku `reading` + RULES applied by code (`noodle/rules.py`) to exactly those dates; **never reads
  or writes a poll**; never submits; 422 if truncated; rolling rate limits per poll + per IP (429 +
  `retry_after`, never a lifetime cap) in `noodle/config.py`.
- POST `/api/noodle/{slug}/settings`, `/remove`: Public, **host-signed** (`noodle/host.py`): split
  days or not + the CROP (first/last day anyone can pick; the first to act claims host), remove a
  guest. Host-only; the host drags crop lines on an always-endless calendar, guests just see the
  crop.
- POST `/api/noodle/{slug}/rekey`: Public, signed by the voter's OLD key: new passphrase and/or name
  (`noodle/rekey.py`). **apps/noodle ARCHITECTURE.md §21**.
- POST `/api/noodle-polls/new`: **Guest tier** (Turnstile), rate-limited per IP (`NEW_RATE`). Starts
  a DRAFT: slug + token bound to the body's `{claim}` key, nothing stored; the host's first commit
  creates it (`noodle/drafts.py`, noodle §21m).
- GET/POST/DELETE `/api/noodle-polls`, `/api/noodle-polls/{ref}`: **Owner-only.** List (file ids +
  mtimes only -- noodle §21d) / create (`{title}`) / delete by slug or id; a guest's `/noodle` page
  never shows the list.
- GET `/api/noodle-polls/created`: **Owner-only.** `{days:{YYYY-MM-DD: n}}` -- polls created per
  day, counted as they are made (`noodle/stats.py`); feeds the owner's chart on `/noodle`.
  **apps/noodle ARCHITECTURE.md noodle §21i**.
- POST `/api/page-error`: Public. A page reports that it broke: `{page, kind, file, line, v}`, each
  on a fixed list, else 400; 10 an hour per address, 200 in all. **ARCHITECTURE.md §20n**.
- GET `/api/page-errors`: **Owner-only.** The counted reports, newest first.
