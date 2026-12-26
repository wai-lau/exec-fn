## 20. Pages and subsystems without a section of their own

### 20a. Auth tiers (cookies, guest set)

![Auth tiers and 401 routing](../arch/20-auth-tiers.svg)

- `session` (`POST /login`, `API_KEY`) = full. `guest_session` (`POST /guest`, Cloudflare Turnstile
  via `auth.verify_turnstile`, secret `TURNSTILE_SECRET`) = guest set: `/mtg`, `/tarot`,
  `/nightfall`, `/graph`, `/UI`, `/security`, `/printer` (read-only), `/zombo` (unlinked),
  `/noodle`, `/noodle-tc`, `/spire` (`/aspira` 301s to it). Pages only, never control routes. Open
  (no cookie): the landing, `/recruiter`, the login/guest pages and `/noodle/<slug>` polls.
- Guest token = a random `secrets.token_urlsafe(32)` PER GUEST, issued at `POST /guest`
  (`auth.issue_guest_token`, 2026-12-09; it was one token derived from `TURNSTILE_SECRET`, shared by
  every guest). The server stores only `sha256(token) -> expiry` in `data/guest_sessions.json`
  (expired lines dropped on the next issue); `auth.is_guest_session` checks it (the router gate, the
  printer and hosaka sockets). The test suites mint one through owner-only `POST /api/guest/token`
  (1 day). `require_guest_auth` takes only `session`/`guest_session` cookies + the admin bearer, no
  guest bearer. `GET /guest` renders the widget and auto-submits on solve (`web/guest_login.js`
  `onGuestVerified`); `GET /guest-login` 302s to `/guest`.
- Both cookies `HttpOnly`, `SameSite=Lax`, `Secure`, **`Max-Age` 400 days**
  (`auth.SESSION_MAX_AGE`). The owner token is `sha256("session:"+API_KEY)` (restart-stable;
  rotating `API_KEY` ends owner
  sessions). Guest tokens are stored, so restart-stable too; delete one line of
  `data/guest_sessions.json` to end one guest's session, the file to end all.
- **Three places that must stay in sync** or a gated page bounces guests to the admin login:
  `_GUEST_NEXT_ALLOWED` (routes_views.py; other `next` values clamp to `/mtg`), the 401 handler's
  prefix tuple in `main.py` (`/mtg /tarot /graph /UI /security /nightfall /zombo /aspira /spire`,
  with `/printer`, `/noodle` and `/noodle-tc` matched EXACTLY so owner-only sub-paths still go to
  `/login`), and the router tiers (`public` / `protected` / `guest_protected`, `routers.py`).
- The owner login form (`web/index.html`) carries a `username` input for password managers.
- **Security headers, every response** (`api/security_headers.py`): `Strict-Transport-Security: max-age=31536000` (no includeSubDomains/preload), `X-Frame-Options: SAMEORIGIN` (printer iframe), `X-Content-Type-Options: nosniff`; a response that sets its own value keeps it. `CacheControlMiddleware` doesn't overwrite a page's `no-store`. Pinned by `tests/test_smoke.py::test_every_response_carries_the_security_headers`.
- **No API schema pages:** `/docs`, `/redoc` and `/openapi.json` are off (`main.py`, 2026-12-22).
  They were open to anyone and listed every route. Pinned by `tests/test_response_headers.py`.

### 20b. `/hq`

7-day planning (`scheduled_day`). Today's timeline = tall LEFT column; other 6 days = full-width
**rows** (`buildBoard`/`dayRowHtml`), vertical day-label spine + horizontal list (`.hq-list-row`,
card `flex-basis` 1/3 capped at 180px, so >=3 show and a wide screen fits more, `--fs-2xs`). Rows
region reserves `--nav-h`.

![/hq sync paths](../arch/20-hq-sync.svg)

- **Reminders are a line, not a card**: one thin line each at the top of their day (`remLinesHtml`,
  `hq-board.js`), in the look of the `/rd` reminders bar.
- **Tight row labels shed parts** (`web/hq-row-label.js`, `fitRowLabels`, run after
  `buildBoard` and on resize): a label that would not fit with 15% slack loses the month,
  then the day number; the weekday stays. One level for all six rows (the tightest label
  decides). Measured in WebKit 2026-12-11: full at 430x932, no month at 382x700, weekday
  only at 382x420.
- Three reload paths (`hq-board.js`), all gated by `hqCanReload()` = not dragging, no `saveTimer`, no `_hqSaving`: monitor SSE `{cards_changed}` -> `exec:cards-changed` -> `load(weekStart)`; SSE re-open (`exec-bubble.js` `src.onopen` after the first); wake after >30s hidden or bfcache `pageshow` -> `load(null)` (re-anchors to logical-today after the 4:30 rollover).
- **`flushUpdates()` must null `saveTimer` before anything else** (`_hqSaving` counts the writes in
  flight, `whileSaving`) or every later reload is silently skipped. Drags save
  `{id, scheduled_day, order}` rows via `PATCH /api/hq` (`hq.bulk_update_scheduled_days`), 600 ms
  after the last one; card-edit and task-done saves go through `PATCH /api/rd` (§20h).
- **A drop that takes a card off its day saves at once and reloads after the save**
  (`saveAndReload`, `hq-save.js`), never on a timer beside it. `load()` fetches first and swaps
  after: a failed GET leaves the board up with a toast, and an answer that arrives mid-drag or
  mid-save is dropped and fetched again when that ends. Pinned by `tests/test_hq_board_browser.py`.
- Board GET is `cache: 'no-store'` (iOS serves a woken tab its stale copy).
- **A first load that fails says so** (`boardLoadFailed`, card-style.js; `/rd` too): the loading
  line becomes "could not load the board, tap to retry", never an empty board.
- Today timeline: **16h view window** (`TL_VIEW_MIN`, hq-core.js) zoomed to fill, rest scrolls.
- Breakdown card = **spine view** (`createGroup`, hq-groups.js): thin spine (tap -> dialog, drag -> move group) + the CURRENT step (`currentStep`) stretched to the card's whole time (`renderTaskBlock`), DONE steps greyed (`.dir-sub.done`) above it, future steps hidden. Tapping a task toggles done (`wireTaskDone`, click-only). Spine height spans ALL steps.

### 20c. `/debug`

Profile notes + cron archive + activity log + mtg log + saved tarot readings, on the shared
**document theme** (chrome.css `.doc-card` / `.doc-h2` / `.doc-chip`, raw palette tokens, no
`--doc-*` layer). `/debug`, `/UI`, `/security` use it (also reused in `rd.css`/`printer.css`);
`/mtg` has its own palette in `chat-doc.css`, `/tarot` the reader mood; `/rd`, `/hq` stay dense;
`/recruiter` has its own `--cv-*` palette. Moltbook plumbing outside the page is deliberately kept
(`morning.py` log rotation, `graph_scrub._is_graph_moltbook`).

### 20d. `/security`

**Guest-gated.** One long page from `data/security.json` via `security.py` `render_security()` (an
inline-SVG map; the bars are HTML rows, `hbar`, so their labels keep the page's text size on a
phone, `_render_page("security", …, guest=…)`). Top to bottom: origin map (hero; `dotmap(zoom=1.2)`,
dot size = volume, bright = SSH-login bots, dim = web scanners), scanner traffic by country |
networks hosting the bots, common endpoints (top 404 probes). **No owner-identifying data** (no
owner IP, attacker-IP table, usernames/bans). **No UA-based "human vs bot" split** (bots spoof UAs,
the "human" bucket inverts the point). The JSON is written OUT-OF-BAND by the **host** cron
`api/scripts/security/refresh.py` (root, outside the container; parses
`/var/log/{auth,nginx/access,fail2ban}.log*`, geolocates via ip-api.com cached in
`data/geo_cache.json`, atomic write, gitignored); `SECURITY_OWNER_IP` feeds only owner-hit
accounting. Missing JSON -> "not generated yet".
Chart colours: green shades only (`G`/`GDIM`,
concrete `hsl` since SVG `fill=` can't resolve `var()`); panels FLAT (`.spanel`, the page is one
`.doc-card`). Nav icon `sentinel`.

### 20e. `/UI` and `/api/ui/usage`

`/UI` — **Guest-gated**, case-sensitive, read-only palette + scale moodboard (edit tokens in chrome.css). Colour tables two per row (hue-ordered, neutrals last, 4 columns padded; card colours = wisp/idea/plan/commitment, non-card `-hsl` = used alpha steps; same-HSL tokens merge, max 4 variations; `SIZE_ALPHA` wisp .15 / idea .25 / plan .8 / commitment 1 in `web/ui.js`). Scale tokens render in the same table format by family (radius, font-family/size/weight/tracking, line-height, blur); spacing, z-layers, `--doc-*` are not shown. One `▼` usage toggle per card (`<details>`, `.clr-usedet`). Admin cookie -> full nav, else guest nav.

`GET /api/ui/usage` — **Public**. `{counts, alphas, alpha_counts, sites}`: `var(--X)` counts, used alphas per `-hsl` token, per-alpha counts, and `sites` (`{token: {α: {site-label: n}}}`, site = nearest CSS selector else filename) across templates, web assets and **all `api/*.py`** (parent and app-submodule dirs alike) (inline CSS in Python would otherwise misflag tokens unused); chrome.css `:root` excluded; bare `hsl(var(--X-hsl))` = α 1.

### 20f. `/nightfall` save slots

Guest-or-full. **Saves are scoped PER CALLER** (`gamesave_store.py`): owner at `data/gamesave_<slot>.json` (permanent, never swept); each guest under `data/gamesave_guests/`, keyed to an opaque `nf_save` cookie (HttpOnly/Secure/Lax, 400-day) minted on the PAGE response (not lazily — `wai-save-sync.js` fires three slot POSTs in parallel). Bearer-key callers count as the owner (`save_identity`). Path component is `sha256(id)[:32]`, so a hostile cookie can't traverse or hit an owner file. Guest saves untouched 90 days are swept on a write counter (`_SWEEP_EVERY` 200, `routes_nightfall.py`, `sweep_stale_guest_saves`); POST bodies cap 64KB -> 413. Pinned by `tests/test_gamesave_store.py`.
Once the folder holds `MAX_GUEST_FILES` (3,000), a guest with no save yet gets a 507; guests who
already have one, and the owner, save as before (`guest_may_save`).

**The `/nightfall-game` mount is an allowlist** (`routes_nightfall.GameFiles`): `static/`, `audio/`
and three named files. The folder is the submodule's whole checkout, and until 2026-12-22 its
`.git`, save files and `node_modules` downloaded without a login. A new top-level asset is added to
`GameFiles`. Pinned by `tests/test_nightfall_static.py`.

### 20g. `/recruiter`

**Public**, static résumé, built from the bare shell (`recruiter_page()` in routes_views.py, `templates/recruiter.html`, `web/recruiter.css`), no nav/fx in light mode. **Light** = plain professional résumé: `--font-doc`, ink headings via page-local `--cv-accent`, plain bullets, skills as a list, no animation; CTA -> the static `web/wai-lau-resume.pdf` download. **Dark toggle** (`#cv-theme`, `recruiter.js`, persisted in localStorage `cv-theme`) flips `html.cv-dark` (token overrides), injects the full 4-layer CRT stack in `_CRT_FX` order (bg -> lines -> crt -> scan), and starts the summary type-out (dark-only; torn down on switch back). Linked from the bottom nav (`cv`, `data-file` icon) and the landing.

### 20h. `PATCH /api/rd`

`?source=` query param (`rd` default / `Exec` / `hq`; `dirs` is a legacy label in
`monitor._SRC_LABELS`). Atomic write. **Merge-by-id, NOT whole-array replace**
(`helpers._merge_cards`): clients send only touched cards with only the fields they own (rd.js `{id,
order}`, plus `column` when it changed; card-dialog the edited card, with `nudge` only when a
breakdown step was edited in that dialog; hq timeline the mutated card); the server shallow-merges
onto disk by id, so omitted fields (esp. server-owned `card["nudge"]`) survive. A sent `nudge`
replaces wholesale. Unknown id = new card. Side-effects run on the merged list:
`apply_patch_schedule` (`rd_patch_schedule.py`: hq<->rd moves; re-pin `dir_start_min` to
`event_time - prep` via `scheduler.timed_start_min` when a timed due_date or `prep_time` changes, a
plain drag is left alone), recurring revival on archived `recur_type` cards, monitor debounce if
significant.

### 20i. The card dialog

**The dialog NEVER scrolls itself** (`web/card-dialog.js`, loaded by rd.html + hq.html): `.cd-box` flex column `overflow:hidden`, `.cd-body` the only scroller, `.cd-actions` a pinned footer. Footer stays on screen via: overlay sized `dvh` with `vh` fallback (iOS `vh` = LARGE viewport; check **430x700** too); overlay pads by `var(--nav-h, 56px)` (nav is at `--z-top` over z-index 50); `body:has(.cd-ov.open) #exec-bubble` hidden. **Scrollbars are SILVER** (`--gray-hsl / 0.45` on `.cd-body`, notes `textarea`, card-graph `.cg-scroll`) because the dialog is tinted to the card colour; Firefox needs `.cd-box, .cd-box *` inside the same `@supports not selector(::-webkit-scrollbar)` guard chrome.css uses. CSS lives in a JS template literal — **no backticks in its comments**.

- **A save that fails keeps the dialog open** with the text in it and says so in the page's toast
  (`calToast` on `/rd`, `showToast` on `/hq`): save, chat, done and exile all go through `_saving`.
  A date nobody can read stops the save the same way; only an emptied field clears the date.
  All four also save every field as typed; done and exile add the column.
  Pinned by `tests/test_card_dialog_browser.py`.

---


### 20j. `/status` (status-box/)

**Public, static, outside the app.** https://wai-lau.net/status/ is written every minute by `status-box/wai-status.py`, run by the HOST systemd `wai-status.timer` as `www-data`, **straight from the `/exec-fn` checkout**, so a commit is live on the next run with no install step. It checks each service in `COMPONENTS` (tv.wai-lau.net, wai-lau.net), appends one line a minute to `/var/lib/wai-status/history.txt` (90 days), and writes `/var/www/status/index.html` + `status.json`. nginx (`status-box/status.conf`, installed as `snippets/status.conf`) serves that folder, plus `chrome.css`, `status.css` and `status.js` from the checkout, so the page keeps its look while the Exec app is down. Moved here from the warrz repo 2026-11-29 (owner decision: the status page is owned by this repo). `sudo bash status-box/install.sh` (re)installs the units and the nginx snippet only.

- **Layout:** title in a transparent strip, a card with the banner and each service (`[OK] name`, description, 90 day bars), then "outage history" in a transparent strip: one row per day, one column per service, "none" in green when a service had none that day.
- **Colours by downtime:** an outage under 15 min Marigold, else Coral; a day bar Coral only past 1
  hour of downtime that day (`dur_class`); bold only over 30 min. A clean day's bar is Chatsubo.
  Each bar is clipped to the middle 60% of its slot (`clip-path`), so the gaps widen without
  changing the count.
- **Owner notes** (Wai, 2026-11-30): one update per service, shown to everyone under its name (no
  description line since 2026-12-09). Stored in `api/data/status_notes.json` by owner-only `GET/POST
  /api/status/notes` (`api/routes_status_notes.py`, file kept 0644 for `www-data`); A note stays
  until the owner clears it with `[edit update]` then `[clear]` (2026-12-09; it used to go after 30
  min of green). `status.js` asks that GET on load and, on a 200, adds `[post update]`/`[edit
  update]` under each service. The page reloads itself each minute from script (meta refresh only in
  `<noscript>`) so it can wait while a note is being typed.
- **Incident** = a run of 5+ down minutes (`MIN_DOWN`; owner rule, 2026-12-07: downtime shorter than 5 minutes does not count; was 2+). `smooth()` flips shorter runs to up before the day bars and uptime % are counted, so a blip shows nowhere in the history; the live `[Down]` state and the banner stay raw. Test a change with `WAI_STATUS_OUT=<dir> python3 status-box/wai-status.py --render-only`.

### 20k. `/exec` + `/privacy` (Google OAuth verification)

Public, no nav, no CRT fx (`routes_legal.py`, `templates/exec_about.html` + `privacy.html`, `web/legal.css` on the `.doc-card` theme). The Google sign-in behind `gcal.py` is an OAuth app named **EXEC**; leaving *Testing* (7-day refresh tokens, §3a) and passing brand verification needs a homepage that names the app and its purpose plus a privacy policy at a different URL. Google rejected `https://wai-lau.net` as both on 2026-12-01. Console: homepage `https://wai-lau.net/exec`, privacy `https://wai-lau.net/privacy`. **The privacy copy states what `gcal.py` reads (fields, 300-char description), that it only inserts events, and that event data goes to Anthropic: change the code, change the page.** Pinned by `tests/test_legal_pages.py`.

### 20l. `/oc`

opencode on Wai's desktop.

Owner-only (`routes_oc.py`, all on `protected`; pinned by `tests/test_oc_routes.py`). Drives
`opencode serve` on the desktop from the phone, the way Claude Code's remote control drives a
desktop session. **No new UI**: `templates/oc.html` is the `/mtg` shell (chat css, `chat-dom.js`,
`typewriter.js`, `mtg.css`), `web/oc.js` swaps the MTG extras for `/new`, `/exit`, `/stop`.
The attached session is server-side (`api/data/oc_attached.json`, `GET/POST /api/oc/attached`),
so every device rejoins it on load and replays its history. `/exit`, or nothing to rejoin
(none attached, or the session is gone), shows a tappable session list (`showPicker`,
`web/oc.css`): newest first with its age, plus `+ new session`. While a turn has produced
nothing yet, a `[ waiting for opencode · Ns ]` line counts up (a cold model load took over a minute,
2026-12-11). An agent turn is many steps, each a minute or two of unrelayed thinking, so after
each tool line an `[ opencode working · Ns ]` count starts until the reply's text arrives (a
"continue" ran 4+ silent steps, 2026-12-12). `/oc?kbdebug` overlays the keyboard geometry
(`web/kb-debug.js`), for chasing the iOS gap between the composer and the keyboard from a
phone screenshot.

**A dropped stream only loses the live view** (2026-12-12: two replies landed in opencode while
the phone showed nothing, and a 100s silent turn streamed fine through nginx, so the break was
the phone's side; the turn log then showed `client gone` each time Wai left the page). The page
aborts the turn's fetch when it gets no byte for 40s (the server keeps alive every 15s) or when it
comes back from the background after 3s+. It then replays the session and, if `/api/oc/status`
says busy, **rejoins the turn live** through `GET /api/oc/follow` (`oc_client.follow_turn`): an
`/event` subscription seeded with the session's messages (`_EventFilter.seed`), so it relays only
what comes next, until the session idles. Page load does the same, so a reload mid-turn rejoins
too. opencode stores a text part as `""` until it ends, so text streamed before the rejoin
appears only in the replay after the turn. Every turn appends one line to the gitignored
`api/data/oc_turns.log` (`chat`/`follow`, session, seconds, frames, `done`/`error`/`client gone`;
never the prompt), the evidence for the next "it showed nothing".

**Compaction is not a reply.** When a session's context fills, opencode appends an empty user turn
(a `compaction` part) and an assistant summary (`summary: true`, `mode: compaction`), and stays
busy while the local model writes it (4+ minutes on a 338-message session, 2026-12-12).
`oc_client._role` gives those their own role, so the live stream and the replay skip them, and the
page shows `[ compacting the session (it got long) ]` instead (a `note` frame). Trap: ordinary
user turns carry `summary` as an OBJECT (`{"diffs": []}`), so only `summary is True` counts.
While the page is only following (a rejoin, not its own prompt) the composer stays open: a new
prompt ends the follow and sends, and opencode queues it behind the busy work.

**The transcript follows new output only while the reader is at its bottom** (owner ask,
2026-12-12): `toBottom()` scrolls only when `stick`; a touch or upward wheel unsticks at once
(the typer's next tick would yank it back and cancel iOS momentum), `touchend`/`scroll` recompute
it (within 40px of the end re-sticks), and sending or tapping the composer forces the end.

Topology: same idiom as hosaka (§4a). `opencode serve` binds the desktop's loopback `:4096`; an
SSH reverse tunnel (`oc-box/oc-tunnel.service`) binds it on the droplet's docker bridge
`172.17.0.1:8133`; the container reaches it at `OC_URL`. Password:
`api/data/oc_password` (read per request) or `OC_PASSWORD` in `.env` = the desktop's
`OPENCODE_SERVER_PASSWORD` (Basic auth, user `opencode`).

A turn (`oc_client.stream_turn`): open `GET /event`, then `POST /session/{id}/message`
(synchronous; returns the finished reply). `_EventFilter` turns part events for that session into
text deltas and one line per finished tool; parts whose message role is not yet known are held,
so the user's own prompt never echoes as the reply. If `/event` fails the POST's reply still
lands. Keepalive comments every 15s beat nginx's 60s read timeout. Probed live on opencode 1.19.5
(2026-12-11): the classic paths still answer beside the newer `/api/...` surface, and assistant
text streams as `message.part.delta` (partID + delta, no part type; reasoning deltas look the
same), so the filter takes a part's type from its earlier `message.part.updated`.

Desktop side: `qwen serve` (mates) runs `opencode serve` inside the qwen bwrap sandbox, same
config and session database as the TUI; `qwen attach` makes the desktop TUI a client of it, so
the TUI and /oc share one live session (`oc-box/README.md`).

### 20m. Phone notifications

`api/phone_push.py`. Two things reach the owner's phone, through her own ntfy server (owner request,
2026-11-24):

| What | Topic | Limits |
|---|---|---|
| every Exec comment (nudges and monitor comments) | `NTFY_TOPIC`, default `exec` | none; cut at 4,000 characters |
| unhandled server errors | `intake`, tagged `to-errors`, so the fixer sees them first | one per matched route every 15 min, 20 a day |

- `run_phone_push` is a lifespan task that listens on the same fan-out as the Discord bridge
  (`monitor_sse._monitor_subscribers`), so no nudge or monitor call site knows about it.
- An error is grouped by the route's template (`route_name`), never by the path the caller typed: a
  caller could otherwise spend the day's alerts on made-up ids and put text in them.
- Off unless `NTFY_URL` and `NTFY_TOKEN` are both set in the environment. A send that fails is
  dropped: a notification never breaks a request or the loop.
