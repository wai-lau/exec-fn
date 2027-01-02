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
order}`, plus `column` when it changed; card-dialog the fields edited in it, `nudge` only when a
breakdown step was; hq timeline what the drag changed, `patchFields`), so what Exec or another
device wrote meanwhile stays; the server shallow-merges
onto disk by id, so omitted fields (esp. server-owned `card["nudge"]`) survive. A sent `nudge`
replaces wholesale. Unknown id = new card when it has a title and column, else an edit to a card
deleted meanwhile: left out, 410 when nothing else was sent. Side-effects run on the merged list:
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
  /api/status/notes` (`api/routes_status_notes.py`, file kept 0644 for `www-data`). A note stays
  until the owner clears it with `[edit update]` then `[clear]` (2026-12-09; it used to go after 30
  min of green). `status.js` asks that GET on load and, on a 200, adds `[post update]`/`[edit
  update]` under each service. The page reloads itself each minute from script (meta refresh only in
  `<noscript>`) so it can wait while a note is being typed.
- **Incident** = a run of 5+ down minutes (`MIN_DOWN`; owner rule, 2026-12-07: downtime shorter than 5 minutes does not count; was 2+). `smooth()` flips shorter runs to up before the day bars and uptime % are counted, so a blip shows nowhere in the history; the live `[Down]` state and the banner stay raw. Test a change with `WAI_STATUS_OUT=<dir> python3 status-box/wai-status.py --render-only`.

### 20k. `/exec` + `/privacy` (Google OAuth verification)

Public, no nav, no CRT fx (`routes_legal.py`, `templates/exec_about.html` + `privacy.html`, `web/legal.css` on the `.doc-card` theme). The Google sign-in behind `gcal.py` is an OAuth app named **EXEC**; leaving *Testing* (7-day refresh tokens, §3a) and passing brand verification needs a homepage that names the app and its purpose plus a privacy policy at a different URL. Google rejected `https://wai-lau.net` as both on 2026-12-01. Console: homepage `https://wai-lau.net/exec`, privacy `https://wai-lau.net/privacy`. **The privacy copy states what `gcal.py` reads (fields, 300-char description), that it only inserts events, and that event data goes to Anthropic: change the code, change the page.** Pinned by `tests/test_legal_pages.py`.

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

### 20n. Browser error reports

A page that breaks says so (owner decision, 2026-12-27). `web/page-report.js` runs first on every
page and posts to `/api/page-error` (`api/page_errors.py`), which counts the report and, the first
time, wakes the Claude chat of this repo.

```mermaid
%%{init: {"flowchart": {"htmlLabels": false}}}%%
flowchart TD
  P["page breaks"] -->|"page, kind, file, line, version"| S["/api/page-error"]
  S -->|"not on the lists"| X["refused"]
  S -->|"counted"| D["page_errors.json"]
  S -->|"first time today"| M["monitoring"]
  M -->|"page-error-kick"| C["exec-fn-events"]
```

- **When:** a script throws or a promise is lost, the page has not finished loading after 45 s, or
  a chat (`/tarot`, `/mtg`, the Exec panel) has no first word after 60 s (44 s on `/tarot`, just
  before that page gives up). At most 3 reports per page load. A hidden tab, a phone that slept, a
  request cut off by a reload and code that is not ours are left out.
- **What is sent:** the page's first path word, the kind of error from a fixed list, our file, its
  line and its `?v=`. Never the error's wording, the full link (a noodle link holds its key),
  cookies or a Referer. The server adds the browser's name and version from its own list.
- **What is taken:** only values on those lists and the name of a file this site serves; one field
  more or a wrong one and the whole report is refused. So a stranger can raise a false alarm but
  cannot put words in front of a Claude that can act. 1 KB each, 10 an hour from one address and
  200 from everyone; the address is not stored.
- **Kept** in `data/page_errors.json`: a count per error, the newest 500, for 30 days. Owner-only
  `GET /api/page-errors` lists them.
- **Wake-up:** one line to the owner's monitoring (`phone_push.send`, topic `intake`, title
  `exec-fn page error`) for an error in a file's current version, once a day per error and 3 a day
  in all. Monitoring checks the line's shape again and runs `scripts/page-error-kick` on the home
  computer, which queues it and starts or resumes the background session `exec-fn-events`.
- **Where it is added:** `asset_version.add_reporter`, the one step every HTML response passes, so
  noodle's and Spire's pages have it too. The tag carries an integrity hash because every script of
  a noodle page must. Only the proxied printer app and nightfall's own bundle page are left out.
- **Safari drops `?v=` from the addresses in a stack**, so the version is read from the page's own
  `<script>` tag. A script without a version is not reported, nor is inline code.
- **It cannot see** a tab that is frozen or closed, a phone without a connection, or a page that
  looks wrong without an error.
- The test suite's requests (`x-ratelimit-exempt`) are checked but never counted.

### 20o. The 404 page

A browser that opens an address that does not exist gets a page (`api/not_found.py`, wired in
`main.py`; owner rule, 2026-12-31, her text): a small 404, one sentence and a link home, on the
landing page's black and green, status 404. "A browser" = GET or HEAD with `text/html` in `Accept`,
outside `/api/`; every other request keeps `{"detail": ...}`. The page is the same for every address
and visitor, and a page behind a sign-in still answers 401 (the redirect to a login) before any 404,
so it does not tell whether a protected file exists. No `web/404.html`: `StaticFiles` would send
that to scripts and images too. Pinned by `tests/test_not_found.py`.

### 20o. `/yt-dlp`

Paste a YouTube link, save the video's sound as YouTube has it (2027-01-02). Guest-gated like
`/mtg` (owner decision, 2027-01-01). It is in the owner's nav only; no public page links to it.

```mermaid
%%{init: {"flowchart": {"htmlLabels": false}}}%%
flowchart LR
  B["browser"] -->|"link"| S["routes_ytdlp.py"]
  S -->|"video id, form, who"| T["reverse tunnel :8133"]
  T --> H["yt_box.py, home server"]
  H -->|"yt-dlp"| Y["YouTube"]
  H -->|"sound file"| S
  S -->|"passed on, not stored"| B
```

- **Why at home:** YouTube answers the droplet's address with "Sign in to confirm you're not a
  bot" (tried 2027-01-01). The home server's address works. Nothing here tries to get past that
  check; if home is turned away too, the page says so.
- **Best quality** is the best sound stream there is (mostly Opus), moved into a plain `.opus` or
  `.m4a` file without a conversion. "Plays everywhere" takes YouTube's own AAC stream, also
  unconverted.
- **The link never travels.** `video_id()` accepts YouTube's hosts only and hands on 11 characters;
  `yt_box.py` checks them again, rebuilds the address, and runs yt-dlp with an argument list, its
  YouTube extractor only, and no cookies.
- **Limits:**

| | Guest | Owner |
|---|---|---|
| Downloads a day | 5 each, 30 together | no limit |
| Length, size | 20 minutes, 60 MB | no limit |
| At a time | 1, and one file kept | any, queued |
| Order | after the owner's | first |
| From YouTube, to the site | 2 MB/s, 1 MB/s | 6 MB/s, 4 MB/s |

- For everyone: one download runs at a time, no playlists, no live streams, a file is kept for half
  an hour, and 8 GB of the home server's disk stay free. The line measured 133 Mbit/s down and 110
  up; the paces keep the TV streams going.
- **A guest's count** hangs on the guest login and on the address, so a new login brings no new
  allowance. Both are kept as keyed hashes in `data/yt_dlp.json` and dropped at midnight. The home
  server gets one hash and shows a job only to the hash that asked. Its log has no video, title or
  asker.
- **The guests' switch** is on the owner's page (`POST /api/yt-dlp/guests`). Closing also ends
  running guest downloads and removes guests' files. It closes by itself when YouTube turns the
  home server away and stays closed until the owner opens it; at 30 a day it is closed until
  midnight. Nothing of this touches the owner's downloads.
- **Home half:** `yt-box/` (install, units, updates, what the tunnel's key may do):
  [`yt-box/README.md`](../../yt-box/README.md). `yt-update.timer` fetches a new yt-dlp daily.
- Tests: `tests/test_ytdlp_routes.py` (the site against the real home service with a made-up
  yt-dlp), `tests/test_yt_box.py`, `tests/test_ytdlp_browser.py`.
