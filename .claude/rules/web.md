---
paths:
  - "web/**"
  - "api/templates/**"
  - "api/routes_*.py"
  - "api/pages.py"
---

# Web app (pages, chat surfaces, the voice)

Loads when a web asset, template or route file is touched. Every page and route, one line
each: `docs/reference/pages.md`. Design detail: ARCHITECTURE.md and `docs/architecture/`.

## Web app

`/` is a public landing page — a ferris wheel of eleven sections (`_landing_html()` in routes_views,
`web/landing.css`, `web/landing-wheel.js`), no auth, no exec bubble; logged-in admins 302 to `/rd`.
The geometry solves itself per viewport (`wheelGeometry`) — never hard-code slot counts.
**ARCHITECTURE.md §9**.

Cyberpunk fx — the shared CRT stack `_CRT_FX`: four fixed `pointer-events:none` layers at
`--z-modal`; **paint order `bg → lines → crt → scan` is load-bearing**. **Never put a
`backdrop-filter`/`mix-blend-mode` layer over anything animated** (it re-reads the whole viewport
every frame, forever), never give `.cyber-scan` a blend mode. `/rd`, `/hq`, `/mtg` dim it to 0.75
via `web/crt-dim.css` with `opacity`, never by rescaling alphas. Both login screens carry it too.
`/` loads `crt-lite.js`: a machine that measures slow frames (no GPU) gets `html.crt-lite`, which
drops the backdrop pane + sweep (5fps → 60fps). **ARCHITECTURE.md §10, §10b-bis**.

Two cookie auth tiers:
- `session` cookie (set via `POST /login`, requires `API_KEY`) — full access. Login form at `GET
  /login` (already-authed visitors redirect to `?next=`/`/rd`).
- `guest_session` cookie (`POST /guest`, solving a **Cloudflare Turnstile** challenge; the page
  auto-submits on solve) — guest set: `/mtg`, `/tarot`, `/nightfall`, `/spire`, `/noodle`, `/graph`,
  `/UI`, `/security`, `/printer` (read-only), `/zombo` and `/yt-dlp` (unlinked, still gated),
  `/noodle-tc`. Each guest gets their own random token (`auth.issue_guest_token`; only its sha256 +
  expiry is stored, in `data/guest_sessions.json`); check one with `auth.is_guest_session`. No guest
  bearer. Tests mint one with owner-only `POST /api/guest/token` (conftest `guest_token()`). `GET
  /guest-login` → 302 `/guest`.

Both cookies: `HttpOnly`, `SameSite=Lax`, `Secure`, `Max-Age` 400 days (`auth.SESSION_MAX_AGE`) —
logins survive restarts because the COOKIE lives long; rotating `API_KEY` revokes owner sessions,
rotating `TURNSTILE_SECRET` revokes guests. **The guest page set lives in three places that must
stay in sync**: `_GUEST_NEXT_ALLOWED` (`/guest` `next`, else `/mtg`), the 401 handler's guest prefix
tuple in `main.py` (`/printer`, `/noodle`, `/yt-dlp` matched exactly), and the router tiers — or a
gated page bounces guests to the admin login. **ARCHITECTURE.md §20a**.

Nav: `R&D` · `HQ` · `DBG` · `BOT` · `GPH` · `UIX` · `12AM` · `SPR` (`/spire`, guest; the Nightfall
Tower icon) · `MTG` · `TRT` · `HSK` · `YT` (`/yt-dlp`, owner) · `3DP` · `NDL` (`/noodle`, owner; the
seeker icon, `/cc`'s until it folded into the panel) · `TV` (`https://tv.wai-lau.net`, Jellyfin on
the home PC — an external link, both navs + landing; nightfall's Sonar icon) · `CV` — fixed 3-char
codes (`_NAV_LABELS`). The guest nav (`_GUEST_NAV_LINKS`) carries the guest-gated ones, pinned
against the landing by `tests/test_landing_nav_parity.py`. Icons are GENERATED traced pixel-art SVGs
(`scripts/trace-icons.py` → `web/icons/`) — edit the script, never the SVGs. Non-ASCII labels
re-font via `.nav-label.glyph`, sized by `transform`, never `font-size`. Standalone launch adds `F5`
(guest nav always). **Exec is NOT a nav entry** — a floating bubble (`#exec-bubble`) under the CRT
stack, hidden while its panel is open: on `/rd`+`/hq` it toggles the panel, elsewhere navigates to
`/hq?exec=open`; guests get none, and `/spire` has none (it covered the build buttons). The panel
speaks (`exec-voice.js`), listens (`exec-mic.js`) and carries NO todo list (2026-11-20) — the
scratch list (`exec-todos.js`) lives only beside the calendar on `/rd`. Non-`full_height` pages
scroll inside `.page-scroll`. **ARCHITECTURE.md §12**.

### The voice (shared engine, shared control)

**Two surfaces speak, one stack does the work.** `/tarot`'s reader and the **Exec panel** share
`web/hosaka-audio.js` (the player + `/ws/hosaka`), **`web/voice-narrator.js`** (the narrator core —
player lifecycle, the persisted on/off, the iOS unlock, the queue, and the controller a typewriter
paces to), **`web/voice-ui.js` + `voice-ui.css`** (the `.voice-mute` toggle and the tap-to-replay
glyph, deliberately position-free like chat-msg.css), `web/voice-util.js` (markdown → spoken prose)
and `web/typewriter.js` (`twGuess`/`twAudio`), and `web/speech-series.js` (a reply spoken sentence
by sentence while it is written; **ARCHITECTURE.md §18a-iii**). `exec-voice.js` and `tarot-voice.js`
are BINDINGS over that core, holding only what is genuinely theirs.

**Which voice, and from which machine, is the load-bearing difference.** Exec speaks **`glados` on
`piper`, which is a container on THIS droplet** — its voice works with the home box asleep. `/tarot`
speaks **`nicole` on `kokoro`, from the home GPU box over the SSH tunnel**, and is the only surface
that can lose its voice (hence `tarotVoice.probeHome()` and the offline note). Exec keeps the
`exec.voice` localStorage key; `/tarot` keeps `tarot.voice`.

**Exec asks before taking the audio session** — no unlock on a random tap or with the voice off; a
line to say with no gesture yet shows the `[ tap to hear Exec ]` overlay (`web/voice-gate.js`),
because iOS's silent-switch loop pauses Wai's music. **ARCHITECTURE.md §4c**.

**OFF means off, not muted**: a muted narrator would still pace the reveal to audio nobody hears.
Nothing is synthesized, no socket opens, `speak()` returns a DEAD controller, and the surface types
at its own fast pace. One flag, no second state to keep in sync.

**Voice goes both ways on both surfaces.** `voice-input.js` is the mic engine + `bindComposer`;
`exec-mic.js`/`tarot-mic.js` are thin bindings. A final result ARMS a send 1s out (`SEND_DELAY_MS`)
rather than sending. **The mic drops everything heard while a reply streams or the narrator
`isSpeaking()`** — else the page answers its own narration. **ARCHITECTURE.md §4c, §7k-bis**.

### Chat surfaces (shared CSS)

`/mtg`, `/tarot` and the **Exec panel** are ONE transcript look in four stacked files, so a
value changes in one place. **`web/chat-dom.js` does the same for the markup**: `chatStreamDiv()`
(the assistant bubble + its waiting cursor) and `chatCaret()` (the contenteditable's drawn caret).
Keep the caret's try/catch: WebKit throws `IndexSizeError` on a stale selection, which blanks the
page mid-send. `/tarot` draws a box cursor instead (`tarot-cursor.js`, ARCHITECTURE.md §14b-iii).

- **`chat-msg.css`** — the vocabulary (`.msg` roles + markers, markdown, composer, and the `.mic`
  prompt states). **Deliberately position-free**, so the same rules work in a panel that slides in
  and a terminal pinned to the window. Loaded by the three pages AND injected on `/rd`+`/hq` by
  `exec-bubble-assets.js` **before** `exec-bubble.css` — order is the cascade, and a swap hands the
  pages' rules the last word over the panel's.
- **`chat.css`** — the full-page shell only: non-scrolling body, `#terminal` pinned to the window,
  `#input-bar` above the keyboard.
- **`chat-doc.css`** — `/mtg`: the document palette + the `--kb-anchor`/`--input-h`
  terminal inset.
- **`chat-reader.css`** — `/tarot` only: the neon reader mood, plus one size and leading for text
  and composer (`--reader-fs`, `--reader-lh`).

**One gutter.** Every marker (`>` `$` `#` `~` `+`) hangs in a fixed `1ch` column (`--chat-gutter`);
`.msg:has(> .msg-mark)::before { content: none }` must sit AFTER the role markers. Dense by design
(`--lh-tight`). **ARCHITECTURE.md §18**.

**A link Exec names is a link Wai can tap.** Prompts (`chat._CHAT_STATIC_PREFIX`, `nudge_llm._TONE`)
require markdown links, never a bare URL or a naked "the link"; `mdHtml()` in
`exec-bubble-assets.js` renders `target="_blank"`. **ARCHITECTURE.md §18f**.

**Headless WebKit will not composite the panel's `backdrop-filter` into a screenshot** — neutralise
it (`backdrop-filter:none`) when verifying the panel, and do not read a blank panel as a regression.

File split, the jump table and the gutter rules: **ARCHITECTURE.md §18**.

## Typewriter

`web/typewriter.js`: every chat surface reveals a reply character by character: `twAudio` paces to
the measured utterance when the voice is on; `twGuess` is the silent pace (`/tarot` 1.25, `/mtg` and
the Exec panel 5; `/tarot` leads the voice by 350ms). Markdown SYNTAX is jumped, never typed, and
costs zero reveal time. The waiting indicator is a blinking block. Each surface **awaits the reveal
before its settle pass**, but narration must start BEFORE that await. A reveal must never hang —
every failure path ends at the guessed pace. **ARCHITECTURE.md §18**.

## A page that breaks

`web/page-report.js` goes in the `<head>` of every page (`asset_version.add_reporter`). It reports
script errors, a page that never finishes loading and a reply that never starts. **A new chat calls
`window.pageReportReply?.()` when it sends, and what that returns at the first word. A new page's
path goes in `page_errors.PAGES`.** Give a script loaded from JS its `?v=`, or its errors go
unreported. **ARCHITECTURE.md §20n**.
