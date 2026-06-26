# exec-fn

Executive-function scaffolding for Wai. Claude runs planning pipeline.

---

## RULES — READ FIRST

**WE ARE ON THE SERVER.** This repo lives at `/exec-fn` on the production server (hostname: main). No SSH or scp needed.

**Template/static file changes are live on next page load** — `api/templates/` files are read from disk per request via `_tmpl()` in `main.py`. `web/static/index.html` is read per request via `_index_pages()` (cached by mtime). `web/` static files are served directly by FastAPI. No restart needed for any of these.

**Python changes are live too** — `./api` is volume-mounted to `/app` (see `docker-compose.yml`) and uvicorn runs with `--reload`, so editing any `api/*.py` on disk auto-reloads the worker. No `docker cp`, no restart, no image drift. (If `--reload` ever misses a change, `docker compose restart api` forces it — but no `docker cp` is needed since the source is mounted.)

**Rebuild only if** `Dockerfile`, `requirements.txt`, `entrypoint.sh`, or `exec-fn.cron` changed:
```bash
docker compose up -d --build
```

**COMMIT after each discrete fix.** Don't batch.

**PRE-COMMIT HOOK** runs automatically on commit: ruff on staged `.py` files, JS syntax + ESLint on HTML templates, stylelint on `web/*.css`, a **palette lint** (`scripts/lint-colors.py`, runs when any css/web-js/template is staged — no new colors or alphas: the allowed `(color, alpha)` pairs are DERIVED from usage, the same extraction `/api/color/usage` feeds /color, and frozen in `scripts/palette-baseline.json`. It rejects (1) any off-snap-scale alpha — scale is `0/0.06/0.12/0.25/0.45/0.6/0.8/1`, (2) any colour using more than **4 non-zero** alpha steps, (3) any `(token, alpha)` pair not in the baseline — a new alpha for a colour or a new colour token, (4) any `var(--*-hsl)` not defined in chrome.css or `LOCAL_ACCENTS`. Every hued colour sits at ≤4 (e.g. `--cyan-hsl` = `0.12/0.45/0.8/1`, matching `--green-hsl`); neutrals (Silver, Smoked Glass) use fewer. Adding a colour/alpha = make the change, eyeball it on `/color`, then `python3 scripts/lint-colors.py --update` to regenerate + commit the baseline), shellcheck on `.sh` files, a **500-line cap** on staged `.py`/`.js` (`api/main.py` allowlisted pending its split), a **no-multiline-inline-JS/CSS** check on templates, **page smoke tests** (`tests/` via pytest, run only when `api/*.py` or templates change — HTTP over every route against the live container on :8080; skips cleanly if it's down or the dev venv is absent, fails+blocks on a broken route), plus a non-blocking reminder to update `CLAUDE.md`/`ARCHITECTURE.md` when source changes. Source of truth is `scripts/pre-commit` (version-controlled); `.git/hooks/pre-commit` is a symlink to it — run `bash scripts/install-hooks.sh` to (re)install on a fresh clone. Run `bash scripts/pre-commit` manually to check before committing. Linter configs are tracked: `ruff.toml`, `eslint.config.mjs`, `.stylelintrc.json`, `package.json`.

**CLAUDE-CODE COMMIT GUARD** (separate from the shell hook above — fires only when committing *through Claude Code*, not bare terminal `git commit`): a PreToolUse hook (`.claude/settings.json` → `.claude/hooks/docs-commit-guard.sh`) blocks a commit that stages `api/*.py`/templates without also staging `CLAUDE.md`/`ARCHITECTURE.md`. Claude updates the docs (or adds `[skip-docs]` to the commit message if none are warranted), then retries. Deterministic detection; doc-writing is the agent acting on the deny reason.

**UPDATE CLAUDE.md** when routes, pipelines, data files, schemas, or naming conventions change.

**NO INLINE JS/CSS in templates; 500-line cap on `.py`/`.js`.** HTML templates carry no multi-line inline `<script>`/`<style>` — extract to `web/<page>.{js,css}` and reference via `<link>`/`<script src>` (a one-liner `onclick=`/touch-detect handler may stay inline). No `.py`/`.js` over 500 lines: split into modules (`main.py`→`pages.py`+`routers.py`+`routes_views.py`+`routes_api.py`; `nudge.py`+`nudge_deadlines.py`+`nudge_llm.py`+`nudge_loop.py`; `monitor_sse.py`) or same-global-scope files loaded in order (`prophecies-core/groups/board.js`, `tarot-view/voice/stream/chat.js` — `tarot-stream.js` holds `streamResponse()` + the typewriter). Both enforced by the pre-commit hook (no allowlist — every file is under the cap). A **per-function** cap also applies: `max-lines-per-function: 100` (skipping blanks+comments), via ESLint on staged `web/*.js` — a ratchet that only fires on files a commit touches (`no-undef`/`no-unused-vars` are off for `web/**` since those are cross-file same-scope globals, not modules).

---

## System overview

| Layer | What |
|-------|------|
| Droplet | DigitalOcean NYC1, `<droplet-ip>`, `wai-lau.net` |
| nginx | Bare-metal, SSL termination, proxies → port 8080 |
| FastAPI | All routes + API endpoints (`api/main.py`) |
| Docker | Single container, `TZ=America/New_York` set in compose |
| Cron | Inside container — fires `POST /api/morning` at 4:30 AM ET |

Models: `claude-opus-4-8` for reasoning, chat, voice, and the nudge graph; `claude-haiku-4-5` for two cheap classification calls — NL date-parse (`card_llm.parse_date_natural`) and gcal event batch-classify (`gcal._haiku_classify_batch`). `classify_card` stays on opus. Auth: `ANTHROPIC_API_KEY` in `.env` — these are pay-per-token API calls, NOT a Claude subscription.

---

## File map

```
exec-fn/
  bootstrap.sh            # one-time droplet setup — safe to re-run
  scripts/                # version-controlled git hooks: pre-commit (lint + page smoke tests + docs reminder) + install-hooks.sh (symlinks into .git/hooks) + lint-colors.py (palette discipline: no new colors/alphas; allowed (color,alpha) pairs DERIVED from /api/color/usage, frozen in palette-baseline.json; `--update` regenerates it) + palette-baseline.json (the frozen per-color alpha allowlist)
  tests/                  # pytest suites vs the live container: test_smoke.py (HTTP over every route by auth tier) + test_exec_voice.py (HTTP: which pages wire the GLaDOS voice scripts — planning=panel, other protected=listener, /tarot+/hosaka excluded) + conftest.py. WebKit/playwright browser suites (marked `browser`, run as dedicated pre-commit steps when their layer changes): test_tarot_progression.py (a reading always progresses) + test_exec_voice_browser.py (Exec speaks its turns in the glados voice — boundary mocked, no TTS box). Run: .venv/bin/pytest tests/ -q (add `-m browser` + `playwright install webkit` for the browser suites)
  requirements-dev.txt    # test-only deps (pytest, httpx) — NOT in the prod image; install into a venv
  docker-compose.yml      # TZ=America/New_York; volume-mounts templates + web/static
  tts-box/                # HOME GPU BOX deploy artifacts (NOT droplet/container): TTS upstream systemd user service (Restart=always) + port watchdog (.sh + .timer) + the reverse-tunnel systemd user service (`hosaka-tunnel.service`, ssh `-R 172.17.0.1:8123`, ServerAlive+ExitOnForwardFailure keepalive) + README to keep the Kokoro/Chatterbox TTS upstream alive AND reachable. Installed on Wai's home box, reached only via the SSH reverse tunnel — can't be deployed from the droplet. When the model server dies the tunnel port still accepts+resets (bound port != liveness), so /hosaka shows "TTS server offline". When the HOME BOX reboots the old droplet-side sshd session squats 172.17.0.1:8123 so the respawning tunnel can't rebind (permanent flap) — fixed by SSH keepalive BOTH sides: droplet `/etc/ssh/sshd_config.d/20-hosaka-keepalive.conf` (ClientAliveInterval 30 / CountMax 3, in bootstrap.sh) reaps the dead session in ~90s, home unit's ServerAlive+ExitOnForwardFailure exits cleanly. GatewayPorts drop-in also captured in bootstrap.sh
  nightfall-incident/     # separate repo (wai-lau/nightfall), volume-mounted
  web/                    # static frontend (index.html, fonts, card-dialog.js, images)
    card-dialog.js        # shared card edit dialog used by kanban/prophecies
    card-style.js         # cardStyle()/chipStyle(): fetch the right --card-*/--cat-* token for a card — no color math in JS
    vendor/vis-network-9.1.9.min.js  # vendored vis-network for /graph + /emet — served same-origin + immutable-cached, replacing two unpkg CDN loads (was 9.1.6 standalone for graph, 9.1.9 dist for emet — version drift, third-party RTT, no shared cache). graph_page() regex-rewrites graphify's CDN <script> (incl. its stale 9.1.6 SRI hash) to this at serve time; emet.html references it directly. Excluded from the pre-commit line cap (web/vendor/)
    chrome.css            # shared chrome + THE PALETTE, hue-based: every color is an H S% L% channel token (--green-hsl etc.); consume as hsl(var(--X-hsl) / α). Category card colors = --cat-*-h/-s/-l base channels (same H S% L% units as the palette) + materialized --card-* size variants (calc offsets, computed once here). No hard-coded palette literals outside this file (page-unique accents may declare local :root vars, e.g. tarot --ember-hsl). Friendly color name authored as a leading `[Name]` in each token's comment (e.g. `--green-hsl: ...; /* [Matrix Green] usage */`; category name on the `--cat-*-l` knob) — /color reads it as the swatch headline
    chat.css              # terminal chat base (mtg, tarot)
    chat-reader.css       # shared merged-input + reader-voice skin on top of chat.css (mtg + tarot)
    landing.css           # public landing page styles (linked from _landing_html)
    emet.css              # /emet skin: fullscreen graph + always-open node-info bottom strip (#side, 45vh, not collapsible) + cyber-fx pinned on top (z 9999, matches /graph). Injected by emet_page
    recruiter.css         # public /recruiter résumé page — LIGHT theme; page-local --cv-* tokens = deepened legible shades of brand hues (green 135 / cyan 188) on off-white card
    recruiter.js          # /recruiter: (1) dark-mode toggle (#cv-theme) — flips html.cv-dark token overrides + injects tarot CRT overlay (.cyber-bg/.cyber-scan), persisted in localStorage; (2) blurb type-out — blanks .cv-summary then re-types it at ~tarot reading pace behind a .cv-caret that vanishes when done. A .cv-fake span's data-decoy types+backspaces a decoy before the real text. Click the blurb to skip to final text. Reduced-motion = instant blurb, no caret
    guru-pink.png         # pink Guru sprite (glasses) — Exec bubble icon
    exec-todos.js         # exec-panel scratch todo list (top section): GET/POST/DELETE /api/todos. window.execBuildTodos(panel) called by exec-bubble.js after buildPanel(); shares its global scope. Items DELETED on checkbox (separate from rd.json cards, which archive)
    # nav icons (27x27 program art): seeker(core) turbo(profs/HQ)
    #   bug(debug) laser-satellite(graph) golem-stone(emet) data-doctor(color) hack2(night)
    #   wizard(mtg) watchman(tarot) radar(hosaka) firewall(standalone refresh, nightfall FireWall padlock)
    #   (sentinel/bitman/fiddle.png now unused)
    hosaka-audio.js       # shared HosakaAudio.createPlayer(): owns the AudioContext + iOS unlock dance + the /ws/hosaka WebSocket + playback of streamed 24kHz float32 PCM via scheduled AudioBufferSourceNodes (NOT an AudioWorklet — iOS-safe: context left at hardware rate, AudioBuffer carries 24kHz and resamples on playback; audio unlocked by a silent buffer-source .start() inside the click gesture; iOS Ring/Silent switch defeated by looping silence.wav through an HTMLMediaElement to move the audio session to "playback"). Exposes speak()/unlock()/flush()/setVolume()/elapsed()/audioDuration()/isUnlocked()/gestureUnlocked()/getAnalyser() + per-utterance onStatus/onFirstAudio/onChunk callbacks. `getAnalyser()` returns an AnalyserNode tapping the gain output (a parallel branch with no onward connection, so it reads the signal without touching the audible path; null before the first unlock()) — used by tts.js's /hosaka playback scope. `isUnlocked()` = live `ctx.state==="running"` (RACY — on Windows Chrome/WASAPI it can read non-running right after a gesture even though playback works); `gestureUnlocked()` = sticky "a user-gesture unlock has run at least once" — the correct gate for "may we speak" since speak() itself resumes a suspended context. Used by tts.js (/hosaka — `tts.html` MUST load this script BEFORE tts.js or `HosakaAudio` is undefined), tarot-voice.js (/tarot narration), and exec-voice.js (Exec bubble narration on /rd + /prophecies). The upstream emits only {start}/coarse-PCM-blobs/{end} — NO per-word/fragment timestamps, so callers sync any visual to the measured audio duration, not to word tags
    voice-util.js         # shared voice helper: `VoiceUtil.stripMarkdown(md)` — flattens markdown to spoken prose (drops code fences/spans, bold/italic, headings, link syntax). Used by tarot-voice.js + exec-voice.js so the strip lives in one place (loaded before both)
    exec-voice.js         # Exec bubble narration: `window.execVoice` over a HosakaAudio player, voice `glados` (backend `piper`, gain 0.95 — glados is peak-normalized to ~1.0 by the upstream (measured worst-case peak ~1.013), so 0.95 is about as loud as it goes without clipping; deliberately louder than tts.js's 0.25 RMS-match trim since Exec should be heard). Speaks EVERY Exec turn — assistant replies, monitor comments, timed nudges — AUDIBLE BY DEFAULT (localStorage `exec.voice`, "0" mutes). Mute button `#exec-mute` (✦ glyph) built by exec-bubble.js in the input line, wired via `mountButton()`. speak(md) strips markdown + any `[bracketed]` spans (Wai's own messages + sys notes are never passed in) then fires the player; no-op when muted / not-yet-unlocked. `armUnlock()` one-shot gesture-unlocks a persisted-on voice so nudges narrate after the first interaction (iOS audio rule); opening the panel (a tap) also unlocks. Mirrors tarot-voice's idioms but with no typewriter to pace (fire-and-forget)
    exec-voice-listener.js  # Exec voice on NON-planning protected pages (the link-bubble pages, no chat panel): loads the same `execVoice` glados player, arms the one-shot gesture-unlock, and subscribes to `/api/monitor/stream` to speak Exec's unsolicited turns (monitor comments + timed nudges) on whatever page Wai is on. No assistant replies here (no chat); mute is the same global `exec.voice` flag the planning panel toggles. Loaded by pages.py on every non-planning protected page EXCEPT /tarot (its own reader voice would clash) and /hosaka (the TTS page itself) — those keep the link-bubble, just without the voice scripts
    tts.js tts.css silence.wav  # /hosaka (HOSAKA) TTS page assets: tts.js drives the SPEAK UI (voice list — id only, no description; clone/playback knobs) on top of a HosakaAudio player (shared audio/WS/iOS core now lives in hosaka-audio.js). Carries VOICE_GAIN, a per-voice loudness trim (effective gain = volume knob * trim) so every voice's default lands at ~80% of the clipping limit (output peak ~0.8) at knob 1.0 — gain = 0.8 / each voice's measured worst-case peak (`{nicole:1.35, glados:0.79, charlie:0.97}`; unknown → 1.0). Default voice = `charlie` (chatterbox clone + RVC) when the upstream offers it; default knob values tuned for charlie (intensity 0.85 / guidance 0.75 / randomness 0.15 / speed 1.1, set as the HTML `value=`; `SPEED_CAP` caps charlie's speed slider at 1.1 — RVC clone degrades past it — via `applySpeedCap()` in `reflectBackend`). The CHATTERBOX CLONE KNOBS — relabeled `intensity`/`guidance`/`randomness` (still send `exaggeration`/`cfg_weight`/`temperature`), each with a small-font `.tts-kdesc` summary — are enabled (un-dimmed + clickable; `.off` dims AND `pointer-events:none`) when the selected voice is a chatterbox clone: the upstream's per-voice `cb` flag is authoritative, falling back to `CLONE_BACKENDS` = {chatterbox, rvc} when `cb` is absent; kokoro/piper honor only speed. The SPEAK button doubles as the status indicator (`setBtn`): `Speak` (ready, clickable) -> `generating...` (on {start}, disabled) -> `speaking...` (on {end}, disabled until measured playback finishes) -> back to `Speak`; offline disables it ("offline"). The speed slider is disabled for the whole generating->speaking lifecycle (`setSpeaking` toggles `speaking` + `#tts-speed.disabled`) since speed is a generation param already sent upstream. `setSpeaking` toggles `.tts.busy`, which freezes + dims (opacity 0.45, `pointer-events:none`) every knob block (clone + playback) for the whole generating->speaking lifecycle — the params are locked into the in-flight utterance. `#tts-status` now carries only diagnostic detail (offline reason / error text). A minimalist PLAYBACK SCOPE (`#tts-wave` canvas, between the Speak row and the clone knobs) is ALWAYS PRESENT — `wave.start()` fires once at DOMContentLoaded (`display:block` + column-width/baseline styling — NOT 100vw full-bleed, since `.tts` clips overflow and a viewport-wide scope would be clipped on wide screens) and the rAF loop runs for the page's life. Each frame `wave` (in tts.js) samples `player.getAnalyser()` for one peak amplitude, pushes it onto the right edge, shifts history left; when nothing is playing the analyser reads silence (or is absent before the first unlock), so the trace sits flat on the baseline. Stroke hue read from the canvas `color` in tts.css (`hsl(var(--green-hsl)/0.8)`, palette stays in CSS). Also drives the top-of-page LIVE CONNECTED-USERS count (`mountPresence()` → `#tts-presence`): opens a dedicated presence WS (`/ws/hosaka/presence`), renders the broadcast `{count}` ("N users connected"), reconnects with capped backoff on drop and keeps the last count on screen (never blanks → no layout shift). See routes_tts.py
    tarot-voice.js        # /tarot reader narration: a MUTE button (#voice-btn in #spread-controls, localStorage `tarot.voice`) + a HosakaAudio player speaking the reader's text with voice nicole (kokoro). Narration is AUDIBLE BY DEFAULT (only `tarot.voice == "0"` mutes); the button does nothing but set the player volume to 0 (muted) or 1 (`setOn` + `speak`) — narration still STREAMS while muted, so the typewriter stays audio-paced either way. tarotVoice.ready() = `player.gestureUnlocked()` (a user gesture has unlocked the player; muting only zeroes volume, it does NOT gate narration — NOT the live `isUnlocked()`/ctx.state, which false-negatives on Windows Chrome and silently dropped the voice). The unmute-tap unlocks iOS audio. The auto-triggered opening turn has no gesture (browsers won't play audio pre-gesture), so until unlocked (`wantsDeferredOpening()`) the opening is GENERATED EAGERLY on load — `streamResponse(holdForGesture)` runs the LLM fetch immediately (don't wait for the click to start thinking) but holds the reveal+voice on the `holdForGesture` promise; `armOpeningUnlock(onGesture)` arms a one-shot first gesture that unlocks audio and resolves it, so the click starts the reading with NO LLM round-trip (~tens of ms to first audio). While held, body gets `opening-pending` (CSS blanks the `.reader-cursor` + `#input-bar`) and a faint `.begin-hint` ("tap anywhere to begin") shows; the gesture clears both. Voice off / already unlocked → opening fires + reveals immediately (no hold, no hint). tarot-chat's drainAudio NEVER hangs on a speak failure: a progress watchdog (audio never starts OR stalls mid-utterance >2.5s) and an error/`!ok` check both `bail()` — which marks the controller ended+failed (so the outer wait loop exits) and finishes the text at the guessed pace. The controller carries `error` (set from the `{type:error}` detail / connection failure / `'no audio'` stall); when voice was on but failed, tarot-chat logs an ACTION-font sys note `[ reader voice unavailable: <reason> ]` (not reader prose) so the failure is visible without breaking the reading. The catch block likewise logs `[ error: ... ]` as a sys note instead of overwriting the reader bubble. When there is NO opening turn (returning mid-reading) tarot-chat instead calls `armPersistedUnlock()` — a one-shot `pointerdown`/`keydown` (capture, in-gesture, no setTimeout) that unlocks the player on first interaction so the next reader turn narrates without a re-toggle. tarotVoice.speak(md) strips markdown (via `VoiceUtil.stripMarkdown`, shared with exec-voice), fires TTS, returns a controller {elapsed(),duration(),ended,ok} the typewriter polls. NOTE: /ws/hosaka accepts EITHER a full `session` OR a `guest_session` cookie, so the reader voice works for guests on /tarot too; only a no/invalid-cookie WS closes 1008 → tarot-chat logs `[ reader voice unavailable: connection failed ]` and falls back to the silent guessed-pace typewriter
    tarot-music.js        # /tarot ambient background music: a looping <audio> element streamed lazily (`preload="none"` -> nothing fetched until play(), so ZERO page-load cost; the browser then streams progressively via HTTP range). 15% bed level, no ducking (voice sits over it). VOLUME IS BAKED INTO THE FILE (re-encoded at 0.15 gain) because on iOS HTMLMediaElement.volume is a no-op AND routing through a WebAudio MediaElementSource SILENCES the element (don't do it — an earlier gain-node attempt killed iPhone playback and also fought the voice player's AudioContext, breaking the opening narration); a plain <audio> with the level baked in is the only thing that plays + stays quiet on both desktop and iOS. el.volume is used ONLY for the desktop fade-in (0->1, 4s, requestAnimationFrame); iOS ignores it and starts at the file's level. Start (and fade) happen on the FIRST user tap (`arm()` one-shot pointerdown/keydown; autoplay is gesture-gated anyway and the fade must begin on the tap, not on load). On first start it also seeks a RANDOM point (`loadedmetadata` -> `currentTime = Math.random()*duration`, 206 range). iOS Ring/Silent-switch defeat: startPlayback() loops a silent `/silence.wav` HTMLMediaElement in-gesture to move the page audio session to the "playback" category (same trick as hosaka-audio.js, NO AudioContext) — without it a plain <audio> is muted by the hardware switch. Stop/play toggle button (#music-btn, ♫ glyph) appended BELOW #reset-btn in #spread-controls (state in localStorage `tarot.music`, default on). Track = web/tarot-ambient.m4a (audio/mp4, ~58MB, gitignored — lives on the server, volume-mounted; MUST be a PROGRESSIVE faststart mp4 at the target volume — re-encode with `ffmpeg -i in -af volume=0.15 -c:a aac -b:a 128k -movflags +faststart -vn out`; a fragmented/DASH mp4 storms range requests on seek). tarot.html loads it after hosaka-audio.js
    data-file.png         # recruiter/cv nav icon: nightfall grid/data.png (3-paper "file" stack) composited onto a Sentinel-orange rgb(252,152,0) tile so it reads like the other solid-bg sprites
    # all *.png gitignored; each nav icon whitelisted in .gitignore
  api/
    main.py               # thin FastAPI entry point: app, lifespan (nudge loop), gzip + cache-control middleware, 401->redirect handler, include_router + static mounts. No routes/helpers — those live in the modules below. CACHE POLICY (`_cache_control`): HTML responses = `no-cache` (shells embed live data); versioned static (`.css/.js/.woff2/.png/...` WITH a `?v=` query) = `immutable, 1yr`; unversioned static = `max-age=86400`. So bumping `?v=` on a changed asset is REQUIRED for clients to see it (browsers cache versioned assets hard). Nightfall (`/nightfall-game/`) manages its own caching
    routers.py            # the 3 shared APIRouters (public/protected/guest_protected) + sub-router includes (nightfall/chat/mtg/tarot). Defined here so route modules decorate them without importing main (would cycle)
    pages.py              # page composition: _build_nav(), _render_page() (cached chrome HTML by mtime), _index_pages(), _tmpl() (per-request template read), nav constants/icons/labels
    routes_views.py       # HTML page routes (landing/login/guest/recruiter, prophecies/debug/color/graph/emet/rd/mtg/tarot/nightfall) + read-only view-data GETs (color/usage, debug/logs, tarot/readings, moltbook log) + /data file serving
    graph_scrub.py        # serve-time scrubbing of graphify's /graph HTML (imported by graph_page): _redact_graph_nodes() blanks leaky node summaries; _drop_graph_book_nodes() cuts the api/tarot/book/ Pollack reference nodes; _drop_graph_moltbook_nodes() cuts the moltbook heartbeat node(s) by id/label/source substring — both via shared _prune_graph_nodes() (drops the nodes + their edges/legend rows/hyperedges, the narrative "shaded region" clusters off the book, e.g. "...gathered into the Chariot's ego"). _name_graph_communities() renames generic "Community N" legend labels + node community_name to a Title-Cased name from each community's dominant source file (run after the drops). _size_graph_by_loc() rescales node size to track line count (file node = whole-file lines, symbol = span to next def) from graph.json's source_location start lines (no file reads — sibling graph.json, sqrt-compressed into ~10..40). Per-line anchored array match (^NAME = [...];$, optional const/var/let) — a non-greedy [.*?] would truncate at a `];` inside a node title. Runs per request so edits survive /graphify rebuilds
    routes_api.py         # JSON API routes: card CRUD (/api/rd GET+PATCH+recalc), morning, prophecies, classify, profile/context, todos (exec scratch list), gcal, parse_date, monitor stream/flush, nudge tick. Holds _atomic_write_json/_log_entries_for_patch/_minutes_late/_recompute_node_deadlines/_flag_triage
    auth.py               # SESSION_TOKEN, GUEST_SESSION_TOKEN; require_auth + require_guest_auth deps
    morning.py            # morning pipeline (build_morning): retrospective, purge stale notes, archive log, roll+restack, reconcile
    scheduler.py          # single home for scheduling: schedule_to_day() (canonical rd->hq promotion + scheduled_day on due day, shared by morning pipeline + exec chat), layout_day() (cron autostack entry point), place_card_today() (intraday slot >= now). SCHED_WINDOW_DAYS=6 (7-day window)
    monitor.py            # exec-bubble monitor: generate_encouragement(), significant-activity detection, + the trailing-60s debounce runtime (schedule_monitor/flush_monitor/_run_monitor) moved out of main
    routes_chat.py        # /api/chat SSE stream + handler (exec planning tools)
    routes_nightfall.py   # /api/gamesave/* + build_nightfall_html() (injects base href, SW unregister, save sync)
    routes_tts.py         # /hosaka TTS page + same-origin reverse-proxy to a home GPU box (Kokoro/Chatterbox) reached over an SSH tunnel on the Docker bridge gateway (TTS_UPSTREAM, default 172.17.0.1:8123). Serves /hosaka (GUEST-or-full auth — `guest_protected`; nav renders guest-tier for non-admins), GET /api/hosaka/voices (guest; proxies the upstream voices list), GET /api/hosaka/health (guest; probes the upstream — `{ok}`/503; a bound tunnel port isn't liveness, only a real response is, so /hosaka polls this to show "TTS server offline" before SPEAK), and the WS /ws/hosaka (public route, but rejects unless a `session` OR `guest_session` cookie matches — so guests get the /tarot reader voice too — proxies the audio stream both ways), plus the WS /ws/hosaka/presence (same cookie gate; live connected-users count — every open /hosaka tab holds one socket, the module-level `_presence` set is the source of truth, `_broadcast_presence()` pushes `{count}` to all on each join/leave). Cookie auth rides the WS handshake (basic-auth doesn't, on mobile). Needs the `websockets` dep.
    entrypoint.sh         # Docker CMD: cron + uvicorn
    exec-fn.cron          # crontab baked into image (4:30 AM ET morning cron only)
    morning_cron.sh       # cron script → POST /api/morning
    gcal_auth.py          # one-time Google Calendar OAuth
    gcal.py               # GCal helpers: fetch_calendar_events, import_gcal_cards, ICS feeds, LLM classification
    helpers.py            # shared helpers: _next_recurrence(), _load_json (mtime cache), _append_rd_log_batch, _now_et
    prophecies.py         # prophecies module: get_week_data(), bulk_update_scheduled_days()
    chat.py               # exec chat: system prompt (+ ACTIVE NUDGE block + EXEC_VOICE GLaDOS persona skin, shared with monitor.py), tool definitions, _dedupe_context, _save_chat/get_chat, append_monitor_comment
    card_llm.py           # one-shot card LLM helpers (not chat): classify_card() category+importance, parse_date_natural() NL due date → ISO. Used by the card API endpoints
    chat_tools.py         # exec chat tool handlers: create_card, exile_card, update_card, schedule_card, update_context, decompose_task, advance_chunk, record_consequences, reschedule_after_consequences
    nudge.py              # nudge ENGINE leaves: card["nudge"] state, eligibility, slot/window math, graph helpers (_first_open/_normalize_graph), clear_awaiting_focused(), active_label(). _factor() biases lead/window by recalibration.factor_for()
    nudge_deadlines.py    # deadline math: card_deadline() precedence, staggered assign_auto_deadlines(), DAG back-schedule of per-node deadlines (compute_deadlines), event terminal node, active_anchor(), morning_reconcile(). Imports nudge leaves one-way
    nudge_llm.py          # nudge LLM calls: decompose_sync/triage_sync/peel_sync/nudge_text_sync (+ _card_brief/_profile_text/_json_call). Imports nudge engine one-way. Nudge text speaks in Exec's GLaDOS voice (`_TONE` = `EXEC_VOICE` from chat + nudge-specific shape: vary the opener every time, drop the contempt on a peeled/overwhelmed step)
    nudge_loop.py         # in-process asyncio nudge ticker (_run_nudge_loop/_nudge_tick/_scan/_fire) — split out of main.py
    monitor_sse.py        # exec-bubble SSE fan-out: push_to_monitor() + _monitor_subscribers (shared by monitor + nudge_loop)
    recalibration.py      # per-category lateness factor (EMA over completions): factor_for(card), recalibrate(log_entries). Consumes `late` telemetry, fed by morning pipeline
    mtg/
      routes.py           # /api/mtg/log + /api/mtg/chat (SSE) + /api/mtg/rule/{number} (rule text for hover/tap preview)
      agent.py            # two-pass stream_chat: pass 1 = research (tool loop, prose discarded, only lookup chips surface); pass 2 = streamed summarize (prompt.SUMMARIZE) — one committed verdict, no think-out-loud / flip-flop / contradicting headline
      prompt.py tools.py lookup.py
    tarot/
      routes.py           # /api/tarot/{spreads,cards,draw,chat}; in-process IP rate-limit on /chat
      agent.py            # streaming tool-use loop with text + tool_call SSE events
      prompt.py           # _PREAMBLE + _OPERATING_RULES; lru_cache build_system(spread_type)
      cards.py            # canonical 78-card list (CARDS, CARDS_BY_ID)
      spreads.py          # SPREADS dict — currently only "three" (Three-Card)
      tools.py            # lookup_card_meaning, set_significator, deal_spread tool schemas + handlers
      lookup.py           # Pollack chapter loader (lru_cache); framework + suits + numerology loader
      book/               # Pollack reference material — never shown to querent
        framework_core.md framework_minor.md framework_three.md framework_celtic_cross.md
        numerology.md
        cards/<card_id>.md  # per-Major chapter (Minors read from suit+numerology)
        suits/{cups,wands,swords,pentacles}.md
      scripts/            # one-off scripts (e.g. download_cards.py)
    requirements.txt
    Dockerfile
    templates/            # volume-mounted → live on save
      kanban.html         # /rd — core kanban; book cards hidden from rd/hq columns
      prophecies.html     # /prophecies — 7-day planning, 3 columns: today (TIMELINE: grid + dir_start_min blocks, drag/resize+drag-out-to-day/unschedule, now-line, past-hider, autoscroll; a card with a breakdown (>=2 steps) renders as a vertical master spine + its sub-steps as their own draggable/resizable blocks to the right (each carries a top-left `✕` that deletes the step — prunes the nudge-graph node, bridging its prereq edges to its dependents, re-picks active_node; dropping below 2 steps reverts the card to a plain block) — sub starts = nudge-node `tl_offset` from the master start, master snaps to the sub bounding box, editing one sub freezes the rest) | next 3 days | last 3 days (small cards). Full week on screen. Books bar moved to core.
      debug.html          # /debug — profile.json + activity logs viewer
      color.html          # /color — read-only palette moodboard; parses chrome.css :root tokens live
      emet.html           # /emet — protected static page; emet_page() injects chrome+cyber-fx+nav like graph (gitignored; edit on-server)
      guest_login.html    # /guest login form fragment ({next} placeholder filled by main.py)
      recruiter.html      # /recruiter — public résumé markup (styles in web/recruiter.css)
      tts.html            # /hosaka — HOSAKA SPEAK UI (no title; the page never scrolls — `.tts` is `overflow:hidden` and the textarea `flex:1 1 0` shrinks/grows so everything fits one screen; Speak button + voice select share one `.tts-row`, clone/playback knobs below). All Iosevka. Assets web/tts.{js,css}
      mtg.html            # /mtg — rules-assistant chat
      tarot.html          # /tarot — spread + reader chat (localStorage state; reading saved server-side on reset)
    data/                 # persistent volume (./api/data → /app/data)
      rd.json             # core kanban cards
      profile.json        # Wai's long-term context notes (replaces context.json)
      activity_log.json   # today's card activity log (archived at 4:30 AM)
      activity_log_MMDD.json  # archived daily activity logs
      chat.json           # exec chat history (cleared each morning)
      gcal_events_raw.json    # cached raw GCal pull (written on full-year imports)
      moltbook-heartbeat.log  # moltbook heartbeat ledger (archived each morning)
      tarot_readings.json     # saved tarot readings (appended by /api/tarot/save on reset; owner-only — logged-in Wai)
      recalibration.json      # {categories:{<cat>:{factor,samples,updated}}} — per-category lateness EMA; written by morning recalibrate step, read by nudge._factor()
      exec_todos.json         # {items:[{id,text}]} — exec-panel scratch todo list; lightweight, separate from rd.json (checkbox = delete, not archive). GET/POST/DELETE /api/todos
```

---

## Terminology

| Term | Meaning |
|------|---------|
| core | Main kanban — all cards (`rd.json`) |
| rd column | Upcoming ideas/backlog — card added here by default |
| hq column | Active working set |
| archives column | Completed tasks |
| exile column | Won't-do tasks |
| prophecies (prof) | 7-day planning view — assigns `scheduled_day` to cards. 3 columns: today (timeline) \| next 3 days \| last 3 days (small cards) |
| scheduled_day | ISO date field on a card indicating which day it's planned for |
| recur_type | Recurrence type; when archived, clone auto-created with advanced due_date |
| reader / querent | Tarot terminology: reader = AI; querent = human |
| Significator | Court card chosen by the reader during Phase 1 to represent the querent; removed from deck before draw |
| frame | Tarot Three-Card frame: `past_present_future` or `situation_obstacle_advice`; relabels position UI |

---

## Web app

`/` is a public landing page (`_landing_html()`, styles in `web/landing.css`) — a vertically-centered column of sections ordered by icon hue (`_LANDING_HUE_ORDER` in routes_views: recruiter · hosaka · graph · nightfall · color · mtg · tarot), each with a Gibson-register blurb + plain description (`_LANDING_BLURBS`/`_LANDING_DESCS`), no auth, no exec bubble. Cyberpunk fx: CRT scanlines/flicker (`.cyber-bg`), sweeping scan beam (`.cyber-scan`), icons scale on hover, boot-in stagger (honors `prefers-reduced-motion`). An `admin` link sits bottom-right → `/login`. Logged-in admins (valid `session` cookie) skip the landing and 302 to `/rd`. Clicking a section follows the 401 redirect to the right login.

Two cookie auth tiers:
- `session` cookie (set via `POST /login`, requires `API_KEY`) — full access. Login form at `GET /login` (already-authed visitors redirect to `?next=`/`/rd`).
- `guest_session` cookie (set via `POST /guest`, requires `GUEST_KEY`) — only `/mtg`, `/tarot`, `/nightfall`, `/hosaka`. Login form at `GET /guest`. `GET /guest-login` is a 302 alias to `/guest` (bookmark compat).

Both cookies: `HttpOnly`, `SameSite=Lax`, `Secure`. `/guest` `next` param is allowlisted (`/mtg`, `/tarot`, `/nightfall`, `/hosaka` only); arbitrary values are clamped to `/mtg`. 401 on an HTML GET redirects protected pages to `/login?next=`, guest pages (`/mtg`, `/tarot`, `/hosaka`) to `/guest?next=`. Both login forms carry a visually-hidden `username` input (autocomplete=username) so password managers can store/fill credentials.

Nav: `core` · `prophecies` · `debug` · `graph` · `emet` · `color` · `nightfall` · `mtg` · `tarot` · `hosaka` (→`/hosaka` TTS, guest-or-full auth; in the guest nav too) · `cv` (→`/recruiter`) — bottom nav, all pages. **Standalone launch** (home-screen / installed web app — detected by `navigator.standalone` or `display-mode: standalone` in the `_build_nav` script, which adds `html.standalone` + sets `--per-row` = ceil(item count / 2)): the nav reflows to **two rows** with one empty icon-cell of padding on each side (`html.standalone .exec-nav` in chrome.css; cell width = W/(per-row+2)). Standalone also appends a **refresh** nav item (`#nav-refresh`, `firewall.png` padlock icon, last slot) — created in JS only when the standalone class is added (counted before `--per-row`), with no href (so the link interceptor skips it) and a click handler that hard-reloads via `location.reload()`; there's no browser chrome to reload from in a home-screen launch. The nav script also tracks the live nav height via a `ResizeObserver` (→ `--nav-h`, taller in two-row mode so pages reserving it don't hide content behind the nav) and, in standalone, intercepts same-origin link taps → `location.href` (prevents Safari kick-out). **Keeping iOS chrome-less across navigation is the manifest's job, not the meta's**: `/manifest.webmanifest` (served by the static mount with `application/manifest+json` via a `mimetypes.add_type` in main.py; linked from `_APPLE_WEBAPP_META`) declares `scope:"/"` + `display:"standalone"`, so iOS treats in-scope page loads as in-app and hides the back/reload toolbar. iOS reads the manifest **at add-to-home-screen time only** — changing it requires deleting + re-adding the icon. **Exec** is NOT a nav entry — it's a floating draggable bubble (`#exec-bubble`, `guru-pink.png` glasses icon, `exec-bubble.js` + `exec-bubble-drag.js`) injected by `_build_nav()` on the planning routes (`/rd` core + `/prophecies`) for non-guests. Clicking/tapping the bubble toggles the Exec chat panel. On every OTHER non-guest page the same `#exec-bubble` renders (identical look via exec-bubble.css, same drag + shared `exec-bpos` position via exec-bubble-drag.js) but a tap NAVIGATES to `/prophecies?exec=open` instead of toggling a panel — wired by `exec-link.js` (a `<div>`, not `<a>`, so a drag can't fire a stray click; nav via `location.href`, which stays in-app under standalone). Guests get no bubble. **Voice:** Exec speaks aloud in the GLaDOS voice (`exec-voice.js`, `glados`/piper over the shared HosakaAudio core), audible by default with an `#exec-mute` toggle in the panel input line (localStorage `exec.voice`, global across pages); Wai's own messages and bracketed sys notes are never spoken. On the planning pages the panel voices assistant replies + monitor comments + nudges. On every OTHER non-planning protected page (except /tarot + /hosaka) `exec-voice-listener.js` loads the same player and voices the unsolicited turns (monitor comments + nudges) that arrive over `/api/monitor/stream`, so a nudge narrates wherever Wai is — /tarot and /hosaka keep the link-bubble but no voice. Audio unlocks on the first user gesture per page (browser autoplay rule); just viewing a page with nothing for Exec to say is silent. The panel's top section is a server-persisted scratch **todo list** (`exec-todos.js`, `exec_todos.json`) — sizes to its content up to half the panel, then scrolls; an add-input sits at the top, a clear divider line under the list, and the chat fills the rest below. Items are DELETED on checkbox (distinct from rd.json cards, which archive). No `/exec` route. Unread monitor count shows as a badge on the bubble. Appending `?exec=open` to core/prophecies opens the chat expanded on load. Bubble position persists in `localStorage` (`exec-bpos`), clamped to viewport. (The standalone `/directives` timeline page was removed — the timeline now lives in the prophecies today column.)

### Pages

| Route | What |
|-------|------|
| `/rd` | Core kanban from `rd.json` |
| `/prophecies` | 7-day planning — assign `scheduled_day` to cards. 3 columns: today (timeline) \| next 3 days \| last 3 days (small cards) |
| `/debug` | Profile notes + activity log viewer + saved tarot readings |
| `/graph` | **Public** (no auth). Self-contained graphify codebase viz from the `./graphify-out` volume (regenerated by `/graphify`), served by `graph_page()` in routes_views.py — chrome.css + cyber-fx bg + bottom nav + `web/graph-overlay.{css,js}` (nav restyle + live physics panel) all injected at serve time so they survive `/graphify` rebuilds. Non-admins get the guest nav (the full nav links to login-gated pages); admins keep the full nav. A few node summaries that would leak internals (e.g. the bearer-auth scheme + the `EXEC_SAY_KEY` name) are scrubbed to `[redacted]` at serve time by `_redact_graph_nodes()` / `_GRAPH_REDACT_IDS` (operates on graphify's embedded `RAW_NODES`; survives rebuilds, same rationale as the improvedLayout patch). The Pollack tarot reference book (`api/tarot/book/` — card meanings/frameworks/numerology, ~110 nodes) is dropped wholesale at serve time by `_drop_graph_book_nodes()` (prefix `_GRAPH_DROP_SOURCE_PREFIX`, via `_sub_json_array()`): removes those `RAW_NODES`, prunes `RAW_EDGES` touching them, drops their now-empty `LEGEND` rows ("Tarot Major Arcana Meanings"/"Tarot Core Framework"/"Celtic Cross Spread"), and drops the `hyperedges` (shaded narrative clusters off the book, e.g. "First-row forces gathered into the Chariot's ego") that reference any removed node — tarot *engine* nodes stay; same survives-rebuild rationale. The moltbook heartbeat plumbing (one read-only route node) is likewise dropped by `_drop_graph_moltbook_nodes()` (substring match on id/label/source). After the drops, `_name_graph_communities()` replaces graphify's generic "Community N" labels (both the `LEGEND` label and each node's `community_name`) with a Title-Cased name derived from each surviving community's dominant source file (e.g. `Community 0` → "Routes API"); `_size_graph_by_loc()` then rescales every node's `size` to track its line count (file node = whole-file lines, symbol = span to the next def) read from the sibling `graph.json`'s `source_location` start lines (no source-file reads — most aren't mounted in the container), sqrt-compressed into ~10..40. Uses a per-line anchored array regex (a non-greedy `[.*?]` truncates at a `];` inside a node title). Separately, `graph-overlay.js` client-side redacts any node *label* >20 chars to `[ redacted ]`, and for any redacted node (server `[redacted]` or client `[ redacted ]`) `patchInfoPanel()` wraps graph.html's global `showInfo()` to blank the node-info Type+Source to "redacted" and remove the neighbors section (Community + Degree stay), reloads the page when the device wakes from sleep (interval-gap >30s → `location.reload()`), and clamps zoom/pan (`setupZoomLimits()`) with hard walls so the viewport holds roughly between 2 and half the non-orphan nodes — translates that intent into min/max scale (viewport world-area vs. node-cloud area) + a pan box (centre clamped to the node bounding box), recomputed live, and clamps in place on each user zoom/drag so the camera stops AT the threshold (no snap-back); programmatic camera moves (tour focus) are skipped (`zoom` params.event == null). Content-hash ETag + `no-cache`. |
| `/emet` | **Protected** vis-network knowledge graph (Wai's personal graph). `emet_page()` in routes_views.py serves the `templates/emet.html` renderer and injects the graph DATA inline as `window.EMET_GRAPH` from `templates/emet-graph.json` (`{meta,nodes,edges}` — `<` escaped to `<`). **Both emet.html + emet-graph.json are gitignored sensitive personal data — never commit** (see memory). Same UI shell as /graph: chrome.css + cyber-fx bg + bottom nav + content-hash ETag/`no-cache` cache-bust. `web/emet.css` skins it: fullscreen graph + an always-open **node-info** bottom strip (`#side`, 45vh, not collapsible) showing the selected node's summary, parent/child links (white glowing ▲/▶ triangles), and observations. Selecting a node recenters the camera, dims+desaturates everything outside the node+children, and glows only the selected node + its edges. Cyber fx pinned on top (z 9999) so scanlines never pan with the graph. Data lives in `api/templates/` (not the public `/app/static` mount) so it stays auth-gated. Nav label = `EMET` (uppercased by nav CSS), icon = `golem-stone.png` (nightfall GolemStone sprite), next to graph. |
| `/color` | **Public** (no auth — palette only, no data). Read-only moodboard: one little table per color, one per row (hue-ordered; neutrals at the end). Title (friendly `[Name]`) above; table padded to 4 columns (the variations — card colors = wisp/idea/plan/commitment, non-card `-hsl` colors = their used alpha steps, empty trailing cols); rows = swatch / opacity / count / effects / per-column usage-site list (each variation's sites, most-used first); usage description under the table. Tokens with the same H S L merge into one (max 4 variations); a non-card token's alpha usages map onto the nearest card size (`SIZE_ALPHA` = wisp .15 / idea .25 / plan .8 / commitment 1) — for card colors the count row is text `(sizes +N)×` of those mapped usages, for non-card it's per-column `×N` from `alpha_counts`. Effects (e.g. blur) sit in their column. Edit colors in chrome.css; this page just watches. Admin cookie → full nav, else guest nav |
| `/nightfall` | Standalone game (semi-public, guest auth) |
| `/hosaka` | **Guest-or-full** TTS page (`guest_protected` — guests welcome). Default voice `charlie`. SPEAK UI streaming audio from a home GPU box (Kokoro/Chatterbox) via a same-origin WS reverse-proxy (`routes_tts.py`); browser only ever talks same-origin so the session/guest cookie carries auth on the WS handshake. A live connected-users count sits at the top (`#tts-presence`, defaults to `0 users connected` so the count landing never shifts the layout) over a dedicated presence WS (`/ws/hosaka/presence`). |
| `/mtg` | MTG rules assistant (semi-public, guest auth). Card names show a Scryfall image preview on hover; rule citations (e.g. `724.1b`) show the rule text on hover/tap (mtg.js `_linkifyRules` wraps them, fetches `/api/mtg/rule/{number}`). |
| `/tarot` | Tarot reading: spread (top, fixed-height) + Pollack-voiced reader chat (bottom); guest auth; per-browser state in `localStorage` (no server persistence). **Reader narration** (`tarot-voice.js`, AUDIBLE by default; works for full `session` AND `guest_session`): the reader's turn is spoken via hosaka (voice `nicole`) and the typewriter paces to the actual audio clock — `tarot-chat.js` holds the text until audio starts (reader "draws breath" behind a blinking cursor), then reveals chars by `charWeight`-shaped schedule normalized to the measured audio duration (preserves punctuation pauses, no drift, self-corrects off `player.elapsed()`). The ♪ button in `#spread-controls` is a MUTE (volume → 0; narration still streams + paces the typewriter). Audio fail / not-yet-unlocked → the guessed-pace typewriter. Optional **ambient music** (`tarot-music.js`, ♫ toggle below the reset button): a looping background track at a 15% bed (baked into the file — iOS ignores el.volume), no ducking, streamed lazily from `web/tarot-ambient.m4a`; starts + fades in (4s) on the first tap, from a random point |
| `/recruiter` | **Public** (no auth). Clean static résumé page for recruiters — **light theme** (the one page that departs from the black palette): white card on off-white, accents = deepened legible shades of the brand hues (green 135 / cyan 188) kept as page-local `--cv-*` tokens in `recruiter.css`, no nav / no cyber fx. Skills render as chips; cyan "Download résumé (PDF)" CTA. Built from the bare shell like the landing (`recruiter_page()` in routes_views.py, markup in `templates/recruiter.html`, styles in `web/recruiter.css`). CTA → Google Doc PDF export. Top-right **dark-mode toggle** (`#cv-theme`, recruiter.js) flips to a green-on-black terminal (token overrides under `html.cv-dark`) with the tarot CRT scanline overlay, persisted in localStorage. Summary blurb types itself out on load (tarot-paced). Linked from the bottom nav (`cv`, `data-file.png` icon) and the landing page (hue-ordered first). |

### API endpoints

| Method | Path | What |
|--------|------|------|
| POST | `/api/morning` | retrospective, purge stale notes, archive activity_log, reset chat (4:30 AM cron) |
| GET | `/api/rd/log` | Today's activity log (last 20 entries) |
| GET | `/api/rd` | Returns rd.json |
| PATCH | `/api/rd` | Update rd.json (source query param: core/Exec/prof/dirs). Atomic write. Runs recurring-card revival on archived cards with `recur_type`. Schedules monitor debounce if any entry is significant. |
| POST | `/api/rd/classify` | Classify card via LLM → category + size |
| GET | `/api/context` | Returns profile.json (alias of `/api/profile`) |
| GET | `/api/profile` | Returns profile.json |
| PATCH | `/api/context` | Replace profile.json `notes` field. Atomic write. |
| GET/POST/DELETE | `/api/chat` | Exec chat history (planning SSE). |
| GET | `/api/todos` | Exec-panel scratch todo list (`exec_todos.json`): `{items:[{id,text}]}`. |
| POST | `/api/todos` | Add a todo. Body `{text}` → appends `{id,text}`, returns the item. 400 on empty. |
| DELETE | `/api/todos/{id}` | Delete a todo (checkbox = delete, not archive). |
| GET | `/api/monitor/stream` | SSE stream — exec-bubble live updates: `{thinking}` / `{comment}` payloads as significant activity rolls in. |
| POST | `/api/monitor/flush` | Force-fire the monitor immediately if there is significant activity since the last comment (bypasses 60s debounce). |
| GET | `/api/moltbook/heartbeat-log` | Plain text of `moltbook-heartbeat.log` (today's heartbeat ledger). |
| POST | `/api/nudge/tick` | Manual one-shot tick of the nudge loop (the in-process asyncio loop in `main.py` runs this every 30s; started from the FastAPI lifespan hook — no cron). |
| GET | `/api/gcal/auth` | Initiate Google Calendar OAuth |
| GET | `/api/gcal/callback` | Receive OAuth code, save token (public; constant-time state check) |
| POST | `/api/gcal/import_cards` | One-time import of GCal events as rd.json cards |
| GET | `/api/prophecies` | 7-day week data starting from `?start=YYYY-MM-DD` (defaults to logical-today): scheduled cards + unscheduled hq cards |
| PATCH | `/api/prophecies` | Bulk update `scheduled_day` and/or `order` on cards; logs `rescheduled` entries with `source=prof`. Cards unscheduled (null) drop back to `column=rd`. |
| GET | `/api/prophecies/log` | Activity log filtered by source=prof |
| POST | `/api/parse_date` | Parse natural language date → ISO via LLM |
| GET | `/api/debug/logs` | All activity log files (today + archived), newest first |
| GET | `/data/{filename}` | Serve file from /app/data/ (path-traversal guarded) |
| GET | `/api/color/usage` | Public. `{counts, alphas, alpha_counts, sites}` — `var(--X)` reference counts + actually-used alphas per `-hsl` token + parallel per-alpha counts + `sites` (`{token: {α-string: {site-label: n}}}`, site = nearest CSS selector else filename), across templates + web assets (chrome.css `:root` block excluded; bare `hsl(var(--X-hsl))` = α 1). Feeds the alpha columns, per-opacity ×N, and per-column usage-site lists on `/color` |
| GET | `/api/mtg/log` | mtg chat history |
| GET | `/api/mtg/rule/{number}` | Rule text for the hover/tap preview (`lookup_rule` by number, e.g. `724.1b`). |
| POST | `/api/mtg/chat` | mtg chat (tool-use over rules) SSE |
| GET | `/api/tarot/spreads` | Spread layouts (position coords/labels) |
| GET | `/api/tarot/cards` | 78-card canonical list (id/name/image) |
| POST | `/api/tarot/draw` | Body `{spread_type, significator_id?}` → fresh draw with reversed flags. Significator removed from deck before draw. No server persistence — client stores in `localStorage`. |
| POST | `/api/tarot/chat` | Body `{messages, spread: {type, revealed, face_down_positions, significator?}}` → SSE stream. Server told only about revealed cards; face-down identities never leave the browser. In-process per-IP rate limit (20 req / 60s). |
| POST | `/api/tarot/save` | Body `{significator?, spread?, messages}` → append reading to `tarot_readings.json`. Called by `resetAll()` before wiping local state. Owner-only: saves only when full `session` cookie present (Wai); guests no-op (their readings stay localStorage-only). No-op on empty reading. |
| GET | `/api/tarot/readings` | Full-auth (`protected`, not guest tarot router) → `{readings: [...]}` from `tarot_readings.json`. Rendered in `/debug` tarot-readings section. |
| GET | `/api/gamesave/{slot}` | Nightfall save slot read |
| POST | `/api/gamesave/{slot}` | Nightfall save slot write |
| DELETE | `/api/gamesave/{slot}` | Nightfall save slot delete |
| GET | `/api/hosaka/voices` | Guest-or-full. Proxies the TTS upstream's `/v1/voices` list (empty list on upstream error). |
| GET | `/api/hosaka/health` | Guest-or-full. Probes the TTS upstream → `{ok:true}` or 503 `{ok:false,detail}`. Liveness = a real response (the reverse-tunnel port stays bound when the home server is down). `/hosaka` polls it to show "TTS server offline". |
| WS | `/ws/hosaka` | TTS audio stream reverse-proxy. Public route, but closes (1008) unless a `session` OR `guest_session` cookie matches (guests get the /tarot reader voice); pumps text/bytes both ways between browser and the home GPU upstream. |
| WS | `/ws/hosaka/presence` | Live connected-users count for /hosaka. Same cookie gate (1008 otherwise). Every open page holds one socket; server tracks them in `_presence` and broadcasts `{count}` to all on each join/leave. Separate from `/ws/hosaka` (the audio socket only opens on Speak). |

### Exec chat tools (bubble overlay)

Bound in `chat_tools._TOOL_HANDLERS`; schemas in `chat._chat_tools()`.

| Tool | What |
|------|------|
| `create_card` | Add card. Default column `rd`; pass `column="hq"` for today. If `due_date` given, runs `_apply_schedule` → `scheduler.schedule_to_day()` (rd→hq on due day if in window, overdue clamped to today; `dir_start_min` for today). |
| `exile_card` | Move card to exile column (drop / won't-do). Clears `scheduled_day`. |
| `update_card` | Edit title/category/size (importance)/estimated_time/prep_time/notes/is_reminder/is_book. Size is a manual importance rating — not derived from estimated_time. `estimated_time` is total (prep+work); `prep_time` is the lead-up slice. |
| `schedule_card` | Set or clear `scheduled_day` via `scheduler.schedule_to_day()`. Beyond 7-day window → sets `due_date` only and parks in rd; inside window → moves to hq with `scheduled_day` (overdue target clamped to today). Target = today auto-assigns `dir_start_min` via `scheduler.place_card_today()` (explicit `dir_start_min` overrides); other days clear it. |
| `update_context` | add/remove/replace a fact in `profile.json`. |
| `decompose_task` | Build/rebuild the card's internal dependency graph (`card["nudge"]["graph"]`) and pick the first chunk. Optional `feedback` rebuilds from the existing breakdown. Not for reminders/events/books. |
| `advance_chunk` | Mark the current step done, surface the next open node; all done → `stage=resolved` (never archives — Wai archives). |
| `record_consequences` | Store Wai's answer to "what happens if this doesn't get done?" — the gate for any deferral of an active-nudge card. |
| `reschedule_after_consequences` | The ONLY path that moves an active-nudge card later. Hard-fails without a recorded consequences answer. Resets loop timing, keeps graph + metrics. |

Tarot tools (separate handler set in `tarot/tools.py`):

| Tool | What |
|------|------|
| `lookup_card_meaning` | Load Pollack chapter for a Major Arcana card. Returns `{error}` on Minor — Minors must be read from suit + numerology in the system prompt. |
| `set_significator` | Reader-side selection of the querent's court card after Phase 1 interview. Frontend fills the Significator slot when this returns. Rejects non-court ids. |
| `deal_spread` | End of Phase 2 — deals the Three-Card spread face-down. Requires `frame ∈ {past_present_future, situation_obstacle_advice}`. Frontend calls `/api/tarot/draw` after this fires. |

---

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
  "recur_type": null,
  "scheduled_day": null,
  "dir_start_min": null
}
```

- `recur_type`: null | "week" | "bi-week" | "month" | "holiday" | "birthday"
- `scheduled_day`: ISO date — which day the card is planned for (Prophecies)
- `dir_start_min`: minutes from midnight — intraday slot for a card scheduled today. Set whenever a card is scheduled for today (exec chat, rd→hq promotion) via `scheduler.place_card_today()`; morning cron autostacks carryover + unpinned today cards from 10 AM via `scheduler.layout_day()`. All scheduling lives in `scheduler.py`. Edited via the prophecies today-column timeline (drag a block) and drives nudge anchoring.
- `size`: **importance** (low→high) `wisp | idea | plan | commitment` — a manual rating, NOT derived from time (estimated_time holds duration; no size→duration mapping). Drives card-fill intensity. Default `idea`.
- `estimated_time`: TOTAL minutes (prep + core work) — the timeline block length read by scheduler + nudge.
- `prep_time`: of `estimated_time`, the lead-up/getting-ready/travel/setup minutes before the real work (`estimated_time - prep_time` = core work). Auto-filled at creation (exec chat `create_card`, `_card_brief` budgets prep-vs-work in decompose). Editable in the card dialog breakdown row as two fields (prep + work); recalculate rebuilds the graph to that split. null for reminders.
- `is_reminder`: true = calendar alert only, shown in reminders bar on kanban
- `is_book`: true = ongoing read — shown in books bar on prophecies, hidden from rd/hq columns in kanban, never scheduled/decomposed (checkbox in card dialog, like `is_reminder`)

**Recurring card revival**: when a card with `recur_type` is archived, a clone is auto-created in `rd` with reset `scheduled_day` and `due_date` advanced via `_next_recurrence()`. The clone's `nudge` state and `dir_start_min` are stripped — each occurrence starts its own loop.

**`card["nudge"]`** (added lazily; absent on most cards): decomposition+nudge loop state — `stage` (`idle|nudging|awaiting|stalled|consequences|resolved`), `graph` (`{nodes:[{id,label,done,depth,created_at,est_min,deadline,tl_offset?}], edges:[{from,to}]}`, edge = `from` precedes `to`; `tl_offset` = a step's start offset in minutes from the card's `dir_start_min`, set when a sub-step is placed on the dirs timeline or its time is edited in the card dialog), `active_node`, `redecompose_count`/`redecompose_at` (metrics), `first_nudge_at`/`next_nudge_at`/`window_deadline`/`last_nudge_at`/`last_user_reply_at` (naive-ET ISO), `awaiting_reply`, `last_nudge_text`, `consequences` (`{asked_at, answer, decision}`), `version`.

---

## Nudge loop (`nudge.py` + `nudge_deadlines.py` + `nudge_loop.py`)

Executive-function scaffolding: a card placed on today's timeline gets a nudge at its slot time; stalls peel a smaller next chunk; due dates are protected behind the consequences conversation.

- **Trigger**: in-process asyncio loop (`_run_nudge_loop` in `nudge_loop.py`, lifespan-started from `main.py`, 30s tick). No cron, no rebuild — state lives on the cards in `rd.json`, so `--reload` restarts just re-arm. `POST /api/nudge/tick` = manual tick.
- **Eligibility** (`_eligible`): `decomposable()` (hq, not reminder/book — events included) AND `scheduled_day == today`. Everything with a plan scheduled today nudges. **Anchor** (`nudge_anchor`): the timeline slot (`dir_start_min`) if placed, else 10 AM (or now if past) — so today-scheduled cards without a slot still nudge without firing pre-dawn.
- **Everything in hq has a plan** (`decomposable()`): each tick, hq cards missing a graph (incl. events — they can have prep steps; excl. reminders + books) get a silent decompose (`_build_graph` — no nudge sent). Events get a plan but never a time-based nudge (`_eligible` excludes them via `is_dir_card`). The breakdown is visible/editable in the card dialog (`web/card-graph.js` SVG DAG, shown when `card.nudge.graph.nodes` non-empty; per-step label, start time (-> `tl_offset`), and estimate (`est_min`) are all editable; edits persist on dialog save, `active_node` recomputed client-side with the same first-open rule).
- **First nudge** = card's placement (`scheduled_day` @ `dir_start_min`). While unfired, `next_nudge_at` tracks the slot each tick.
- **Fire**: decompose on first fire (one LLM call → graph + first chunk + nudge text), else nudge text for the active node. Delivered via the monitor SSE channel + `chat.json` `role=monitor` — same pipe as encouragement comments, zero frontend.
- **Stall**: no reply within `clamp(estimate × 2.6, 45, 240)` min → peel a tinier first sub-step (1-minute floor — "open the app and load the file" is fine, no sub-second flicks; enforced in code by `max(1, est_min)` in `apply_peel`/`_normalize_graph`), inserted as a prerequisite of the stalled node. Any exec-chat user turn counts as a reply and restarts the window.
- **Due-date protection**: `schedule_card` refuses to defer/unschedule an active-nudge card; `record_consequences` → `reschedule_after_consequences` is the only later-day path.
- **Morning (4:30)**: `morning_reconcile()` re-anchors placed-today cards to a fresh first nudge at the restacked slot and disarms others to `idle` (re-arm on their day); never leaves a past-dated `next_nudge_at`.
- **Failure backoff**: per-card 5-min in-memory retry delay on LLM errors; in-flight set prevents double fire.
- **Lateness recalibration** (`recalibration.py`): every completion (`moved→archives`) is tagged with its `category`; late ones (`completed_late`) also carry `minutes_late` + `estimated_time` (`_log_entries_for_patch` / `_minutes_late` in `routes_api.py`). The morning pipeline folds the day's completions into a per-category EMA `factor` (`recalibrate()`), bounded [1.0, 2.0] — late tasks push it up (∝ how late), on-time pull it back toward 1.0. `nudge._factor(card)` reads it and biases `_lead()` (reserve more time), `window_for()` (wider stall window), and `active_anchor()` (nudge earlier) — so a chronically-late category starts sooner with no manual estimate change. Missing/broken store → factor 1.0 (loop never breaks). **GATED OFF** (`recalibration.ENABLED = False`) pending real data: `factor_for`/`recalibrate` no-op (factor 1.0). Telemetry (the `late`/`minutes_late` tags) keeps accruing in archived logs. Late card-action shipped 2026-06-09 (dbfe999) — flip `ENABLED` on once the archives hold a meaningful sample.

---

## Morning pipeline (`POST /api/morning`) — 4:30 AM ET

1. Read today's `activity_log.json`
2. **Retrospective** — extract durable facts only (preferences, relationships, recurring habits) from the day's activity, append to `profile.json`. Never writes time-bound, event-specific, or task-status entries.
3. **Recalibrate** — fold the day's completions into per-category lateness factors (`recalibration.recalibrate`); read before the log is archived.
4. **Purge** — remove time-specific expired notes from `profile.json`
5. **GCal import** — pull calendar events 14 days ahead as cards
6. Archive `activity_log.json` → `activity_log_MMDD.json`, reset to `[]`
7. Archive `moltbook-heartbeat.log` → `moltbook-heartbeat_MMDD.log`, reset to `""`
8. Roll past-dated `scheduled_day` on rd/hq non-event cards forward to today (events don't roll — a past event already happened), auto-promote rd cards with a `due_date` inside the 7-day window to hq (rd->hq via `schedule_to_day`; **events included** — they promote but never time-nudge), then `scheduler.layout_day()` autostacks carryover + unpinned today cards from 10 AM (preserves cards already placed for today), then `nudge.morning_reconcile()` re-anchors nudge state to the fresh layout
9. Clear `chat.json`
10. Dedupe `profile.json` notes

---

## Exec monitor

`monitor.py` produces unsolicited comments after significant card activity — in Exec's GLaDOS voice (`EXEC_VOICE`, shared with chat), backhanded observations rather than warm encouragement. Trigger = move to archives/exile, or book-card update. `main.py` runs a 60s trailing debounce (`_schedule_monitor`); `POST /api/monitor/flush` bypasses the wait. The model generates the comment with context = profile.json + hq cards + books-in-progress + today's schedule. Subscribers receive `{thinking}`/`{comment}` via `/api/monitor/stream` SSE. Posted comment is written to `chat.json` as `role=monitor` so the exec bubble shows it on next load. Every stored message (conversation + monitor) carries a server-side `ts` (ISO-UTC); `chat.json` is kept as ONE chronological stream sorted by `ts` (not conversation-then-monitor), so the bubble renders monitor comments/nudges interleaved in time order rather than dumped at the bottom. `_save_chat` carries each conversation message's original `ts` forward by index (the convo only grows by append) and stamps new tail messages `now`; `append_monitor_comment` stamps + re-sorts. The `ts` key is stripped from the incoming conversation in `routes_chat` before it reaches the Anthropic API (which rejects unknown message keys).

---

## Tarot reading flow

Server has no per-session state. The client (`tarot.html`) drives the reading via `localStorage`-stored `messages`, `spread`, `significator`, plus bracketed `[event marker]` user-messages emitted on UI actions (open, choose Significator, draw, turn a card).

Phases (enforced by `tarot/prompt.py` system prompt):
1. **Phase 1** — Significator interview. Bot asks ≥5 single-question turns (one open question, ≤30 words, ends in `?`), silently maps answers to a court card via private rank/suit cheatsheet, then on the exit turn declares the card, calls `set_significator`, and asks Phase 2's opening question.
2. **Phase 2** — Query dialogue. Up to 4 clarifying exchanges, then names the heart of the query + chosen frame and calls `deal_spread`.
3. **Phase 3** — Spread drawn face-down. Bot invites the first position turn.
4. **Phase 4** — One card per `[turned ...]` event. Calls `lookup_card_meaning` for Majors; reads Minors from system prompt's suit + numerology. Ends by naming the next position.
5. **Phase 5** — Synthesis once all three cards revealed. Two-paragraph max.

Frontend sends `[opened /tarot; ...; time=HH:MM <band>]` markers; the time band drives the opening atmospheric image (Gibson register).

Privacy: server only sees revealed cards. Face-down identities live in the browser; the request body carries face-down *positions* only, never `card_id`s.

---

## Cron

Config baked into image at `/etc/cron.d/exec-fn`.

| Schedule | Task |
|----------|------|
| 4:30 AM ET | `morning_cron.sh` → `POST /api/morning` |

Logs: `docker compose logs api` or `docker compose exec api tail -f /var/log/exec-fn.log`

---

## Docker volumes

| Volume | Mount | Purpose |
|--------|-------|---------|
| `./api/data` | `/app/data` | Persistent data |
| `./api/templates` | `/app/templates` | Templates (hot-reload) |
| `./web` | `/app/static` | Static files (hot-reload) |
| `gcal-auth` | `/root/.config/gcal` | Google Calendar token |

---

## Droplet

OS: Ubuntu 24.04 · IP: `<droplet-ip>` · Domain: `wai-lau.net`

- nginx: HTTP 80 → HTTPS redirect, HTTPS 443 → localhost:8080
- Certs: `/etc/letsencrypt/live/wai-lau.net/` (auto-renews)
- SSH: password auth disabled, fail2ban active
- Container: `restart: unless-stopped`

Fresh setup: `bash bootstrap.sh`.
