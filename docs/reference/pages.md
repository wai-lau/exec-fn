# Pages

Every page the app serves, one line each. Indexed from CLAUDE.md and
`.claude/rules/web.md`; design detail lives in ARCHITECTURE.md.

- `/rd`: R&D board: four columns; down the left half, top to bottom: the books bar, a date bar
  (`web/rd-date.js`), a month calendar (`web/rd-calendar.js`), the reminders bar (books/reminders 3
  chips each, scroll for more); the scratch todo list `#rd-notes` fills the right half from the page
  top to the reminders' bottom. One pill per card, length by duration (task/process/project/titan),
  brightness by importance, rotated + bin-packed per day into the least room (`packCalDots`); drag a
  card onto a day to schedule it. Archiving PRESERVES `scheduled_day`. Gesture surfaces need
  `touch-action:none` + window listeners, no `setPointerCapture`; bar heights via `ResizeObserver`.
  Desktop and sideways phone: three columns (books + reminders, calendar, notes) with draggable
  splitters, the calendar fitted to its cells (`web/rd-split.js`, §8j).
  **ARCHITECTURE.md §8**.
- `/hq`: 7-day planning: today's timeline = tall left column (16h window), other 6 days = rows
  (`dayRowHtml`). Stays in sync with `rd.json` via SSE `{cards_changed}`, SSE reconnect and wake
  catch-up, all gated by `hqCanReload()` — **`flushUpdates()` must null `saveTimer` as its first
  statement** or every reload is silently skipped. Breakdown cards render as a spine view; tap a
  task to mark it done. **ARCHITECTURE.md §20b**.
- `/debug`: Profile notes + cron archive + activity logs + mtg log + saved tarot readings, on the
  shared **document theme** (`.doc-card`/`.doc-h2`/`.doc-chip` in chrome.css, raw palette tokens, no
  `--doc-*` layer). Moltbook plumbing outside the page (`morning.py` log rotation,
  `graph_scrub._is_graph_moltbook`) is deliberately kept — not dead code. **ARCHITECTURE.md
  §20c**.
- `/security`: **Guest-gated.** Bot/scanner traffic page (`security.py` `render_security()`) from
  `data/security.json`, written out-of-band by the HOST cron `api/scripts/security/refresh.py`.
  **Renders no owner-identifying data** (no owner IP, attacker-IP table, usernames). Deliberately no
  UA-based human/bot split. **ARCHITECTURE.md §20d**.
- `/graph`: **Guest-gated** (Turnstile). graphify codebase viz from `./graphify-out` (rebuilt
  nightly 05:00), served by `graph_page()` in `routes_graph.py`. **Every transform is applied at
  SERVE time to graphify's emitted HTML/JS, never an edit to the generated file** (rebuild
  overwrites it); memoised per artifact + tier, warmed by `run_graph_warm_loop`. `_externalise_boot`
  MUST run last. Layout is BAKED nightly by `scripts/graph-layout.py` (wide + tall); **any
  drop/merge change alters `graph_layout_key` → re-run the bake**. Server modules
  `graph_scrub/style/geometry/layout.py`; client `web/graph-cover.js`, `graph-overlay.js` + 17 more
  `web/graph-*.js` in load order (`_GRAPH_OVERLAY_JS`). Keep `_GRAPH_BG` equal to `--bg-hsl`.
  **ARCHITECTURE.md §11g** + §11a–f (history: **ARCHAEOLOGY.md §11**).
- ~~`/emet`~~: **UNLINKED 2026-09-10** — nav entry removed and `import routes_emet` dropped from
  `main.py`, so `/emet` + `/api/emet/*` are 404 and nothing reaches the home-box MCP. The code is
  deliberately KEPT in tree (`api/routes_emet.py`, `api/emet_client.py`, `api/templates/emet.html`,
  `web/emet.{css,js}`, the `golem-stone.png` icon) — re-link by restoring the `main.py` import and
  the four `emet` entries in `pages.py`'s nav tables
  (`_NAV_LINKS`/`_NAV_HREFS`/`_NAV_ICONS`/`_NAV_LABELS`). It was an owner-only test harness for
  Wai's emet knowledge-graph MCP (FastMCP on the home box, reverse-tunnelled to
  `172.17.0.1:8125/mcp` like hosaka/printer), wrapping its recall/scope/ask tools 1:1.
- ~~`/cc`~~: **FOLDED INTO THE EXEC PANEL 2026-09-29** — page, nav entry and `web/cc*.{js,css}`
  removed; `/cc` is 404. The panel on `/rd`+`/hq` has everything it had (tool lines, SVG diagrams,
  dropped files, `/new` `/list` `/back` etc., interrupt, status bar): the `web/exec-*.js` family +
  `exec-term.css`. **ARCHITECTURE.md §7** (panel §7f–§7l). Agent behind it: Claude Code speaking as
  Exec on the droplet HOST as `cc-agent`, the git SUBMODULE `claude-box/` (repo
  `wai-lau/cc-sidecar`; rules, sandbox, tool allowlist, persona: `claude-box/CLAUDE.md` +
  `ARCHITECTURE.md`; the live copy is `/srv/cc-agent/`, so edits change nothing until `sudo bash
  claude-box/setup.sh`). exec-fn side: `cc_client.py` + `routes_cc.py` (`/api/cc/*`, transport
  `172.17.0.1:8129`), `routes_exec.py` + `exec_tools.py` + `exec_context.py` (sidecar-token auth),
  `cc_title.py`, `exec_panel.py`. **Owner-only, must NEVER move to `guest_protected`** — it hands
  the caller a shell on the host (pinned by `tests/test_cc_admin_only.py`, §7b). A run outlives its
  caller (§7k); a busy sidecar makes `/api/cc/query` wait up to `CC_BUSY_WAIT` (§7a);
  `scripts/cc-probe-daily.sh` (5:20 host cron) re-probes the tool allowlist when the SDK version
  changes (§7c-bis).
- `/UI`: **Guest-gated** (case-sensitive). Read-only palette + scale moodboard, live counts from
  `/api/ui/usage`. Edit colours/scale in chrome.css; this page only watches. **ARCHITECTURE.md
  §20e**.
- `/nightfall`: Standalone game (guest auth). **Save slots are scoped PER CALLER**
  (`gamesave_store.py`): owner at `data/gamesave_<slot>.json`, guests under `data/gamesave_guests/`,
  keyed by an `nf_save` cookie minted on the PAGE response and hashed before touching the
  filesystem. Replaced global slots that let guests overwrite Wai's save (2026-09-01); pinned by
  `tests/test_gamesave_store.py`. **ARCHITECTURE.md §20f**. Game internals + build:
  **nightfall-incident/ARCHITECTURE.md** (a submodule).
- `/hosaka`: **Owner-only** (since 2026-11-10; `/api/hosaka/health` + both sockets stay
  guest-or-full for `/tarot`) TTS page (default voice `charlie`) streaming from the home GPU box via
  a same-origin WS proxy (`routes_tts.py`). Presence count (`/ws/hosaka/presence`; `/tarot` readers
  count too) and an owner-only GPU-mode strip (`web/gpu-mode.{css,js}`): lomo (nicole + glados) /
  homo (all), or "unavailable" when the home server is down; it live-syncs over SSE.
  **ARCHITECTURE.md §4**.
- `/yt-dlp`: **Guest-gated, unlinked for guests.** Paste a YouTube link, save its best sound. The
  home server downloads (`yt-box/`), `routes_ytdlp.py` holds the guests' limits and their switch;
  the owner has no limits. **ARCHITECTURE.md §20o**.
- `/printer`: Wai's ELEGOO Centauri Carbon, reverse-proxied from the home LAN (`routes_printer.py`,
  `printer_proxy.py`, `printer_camera.py`, `printer_status.py`). **Owner**: the full SPA (drives the
  machine). **Guest**: read-only camera (pulled via `/printer/frame`, ~10fps) + job strip, no
  controls. Read-only is enforced by which ROUTES a tier reaches (`/printer/{path}` and
  `/ws/printer` stay owner-only). **Bump `REWRITE_VERSION` when a rewrite rule changes**;
  `/printer/video` must stay on the `public` router with its tier checked in-handler.
  **ARCHITECTURE.md §6**.
- `/mtg`: MTG rules assistant (semi-public, guest auth). Card names show a Scryfall image preview on
  hover; rule citations (e.g. `724.1b`) show the rule text on hover/tap (mtg.js `_linkifyRules`
  wraps them, fetches `/api/mtg/rule/{number}`). The `lookup_card` tool (`mtg/lookup.py`) returns
  each card's official WotC **rulings inline** (`_attach_rulings` folds `rulings-slim.json` into the
  summary) — one call pulls ALL of a card's info, so the model reasons from the deciding rulings
  rather than oracle text alone (`lookup_rulings` is now a bare-oracle_id fallback). Names match
  without case, accents or curly apostrophes, and a real card wins over a token. A failed turn
  is an `error` event (as on `/tarot`): one status line, never typed, saved or sent back as the
  answer.
- `/tarot`: Tarot reading (guest auth), five-phase flow (§ *Tarot reading flow*), state in
  `localStorage`, no server persistence. The first reader turn is pre-generated per hour
  (`web/tarot-opening.js`, `api/tarot/openings*.py`, `data/tarot_openings/`); `/api/tarot/warm`
  loads models meanwhile. Narration `nicole` comes from the home box — the one voice that can go
  offline, and the page says so. Chat holds only reader/querent prose; sys notes go to the
  `#tarot-status` bar (`isHiddenLine()`). A reading always resumes; a failed turn is voided with a
  `[ try again ]` line (§14f). With the voice on, a live turn is spoken sentence by sentence while
  it streams, and a turned Major's chapter is looked up before the model call (§14g). Mic via
  `tarot-mic.js`. `web/tarot-ambient.m4a` is gitignored and **the server holds the only copy**; set
  its level by measuring dBFS. **ARCHITECTURE.md §14**.
- `/zombo`: **SECRET + guest-gated** — unlisted is not a tier (still in `_GUEST_NEXT_ALLOWED`, the
  401 prefix tuple, `GUEST_PAGES`). The real 1999 Flash intro via Ruffle, **hotlinked** from
  welcometozombo.com, never vendored (`web/zombo-flash.js`, `api/routes_zombo.py`). Traps: Ruffle
  needs `base`; hand over on `loadedmetadata`, never `load()`; colour/jitter by class from a running
  index, never `:nth-child`. The newsletter link is rewritten in the loader's bytes at equal length.
  **ARCHITECTURE.md §19**.
- `/status`: **Public, static, outside the app**: written every minute by the HOST
  `wai-status.timer` running `status-box/wai-status.py` from this checkout (edits live next minute);
  nginx serves it + `status.css/js` + `chrome.css`. Owner notes under each service
  (`/api/status/notes`, kept until the owner clears it). **ARCHITECTURE.md §20j**.
- `/recruiter`: **Public.** Static résumé (`recruiter_page()`, `templates/recruiter.html`,
  `web/recruiter.css`), light theme on page-local `--cv-*` tokens, no nav. Dark toggle (`#cv-theme`)
  → terminal look with the full 4-layer CRT stack and the summary type-out (dark only).
  **ARCHITECTURE.md §20g**.
- `/exec`, `/privacy`: **Public.** EXEC's homepage + privacy policy for Google OAuth verification
  (`routes_legal.py`); privacy copy must match what `gcal.py` does. **ARCHITECTURE.md §20k**.
- `/noodle-tc`: **Guest-gated** like `/noodle`: the SAME poll app in the Tarid Change look (+
  `/noodle-tc/<slug>`, public by link); `/noodle` wears the same structure since 2026-11-10; the two
  differ only by the tokens-only palette they open on (both `noodle-sand.css` since 2026-12-02; dark
  + five editor schemes on the chevrons), drift-tested; chevrons switch palettes, kept in the
  browser only. One backend, one set of polls; in the guest lists (`_GUEST_NEXT_ALLOWED`, 401
  handler) and both slug masks. **apps/noodle ARCHITECTURE.md §Front ends**.
- `/spire`: **THE SPIRE** — spiral tower defence, **its own repo `wai-lau/spire`, the submodule
  `apps/spire`** (2026-10-14). `/aspira` 301s to it; files/code/nav key keep `aspira`.
  **Guest-gated** (Turnstile), nav `SPR` + landing wheel, icon `tower`; no nav bar, no CRT stack.
  **Commit INSIDE `apps/spire`**; its `CLAUDE.md` + `ARCHITECTURE.md` (the old §22) hold the design,
  balance, simulator and every trap.
- `/noodle/<slug>`: **noodle** — Doodle-style poll, **its own repo `wai-lau/noodle`, the submodule
  `apps/noodle`** (2026-10-14). **Public by unguessable link; `/noodle` is GUEST-tier** (Turnstile;
  any guest may start a poll); no site nav on any noodle page, the favicon top-left links home (like
  /spire); the owner API lists (ids only), creates and deletes. On the landing wheel and the guest
  nav (`NDL`); also in `_GUEST_NEXT_ALLOWED` and the 401 handler (exact `/noodle`). Encrypted at
  rest keyed by the link, end-to-end since 2026-10-09; **imports no other app module**
  (`apps/noodle/tests/test_noodle_isolation.py`); `routers.py` mounts its routers and injects owner
  detection + the SRI resolver (`pages.set_sri`; every noodle page is verifiable and under the
  strict CSP, noodle §21m). **Commit INSIDE `apps/noodle`**; its `CLAUDE.md` + `ARCHITECTURE.md`
  (the old §21) hold the crypto, the page parts and every trap. Owner key reset: `docker compose
  exec -w /app/apps/noodle/api api python -m noodle.reset <slug> "<name>"`.
