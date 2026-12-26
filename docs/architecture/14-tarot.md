## 14. `/tarot` — the reading surface

Guest auth. Spread (top, fixed-height) + Pollack-voiced reader chat (bottom). Per-browser state in `localStorage` (`messages`, `spread`, `significator`, `reading_id`); a reading **always resumes** and the owner's is also kept on the server after every turn (§14f). Prompt/phase logic in `api/tarot/prompt.py`; routes in `api/tarot/routes.py` (per-IP limit 20 req / 60s on chat, history capped at 60 messages).

![Reading phases](../arch/14-reading-phases.svg)

Bracketed `[event marker]` user messages drive the flow (`[opened /tarot; …; time=HH:MM <band>]`, `[chose Significator: …]`, `[drew a Three-Card spread; …]`, `[turned **Pos**: Card, upright|reversed]`). Phase 1: minimum five single-question turns (one open question ≤30 words), then the exit turn declares the card, calls `set_significator`, asks Phase 2's opening question. Phase 2: at most four querent answers, then names the heart + frame (`past_present_future` / `situation_obstacle_advice`) and calls `deal_spread`. Phase 3: face-down (the frontend prints the first flip invite). Phase 4: one card per `[turned …]`; `lookup_card_meaning` for Majors, Minors from suit + numerology in the prompt. Phase 5: two-paragraph synthesis. Server sees only revealed cards; face-down identities and `card_id`s never leave the browser. Returning querent with a Significator skips Phase 1.

### 14a. The status bar carries what the chat no longer says

A fixed **status bar under the cards** (`#tarot-status`, tarot.css; height `--status-h`, 3rem) sits
between the spread and the nav; the spread, input bar and `#terminal` insets all reserve
`--status-h` at the bottom. It holds two dim whole-line credit links (Pollack's *78 Degrees of
Wisdom*; card back by u/vegetablebasket) under a single-line `#tarot-statusline` holding the LATEST
bracketed sys note (`set_significator`/`deal_spread` results, `reader voice unavailable`).
`setStatus()` (tarot-view.js) writes it, but the line is **`display:none`** (db0018dc), so nothing
the querent must act on may live there: a failed turn goes in the scrollback instead (§14f). **The
chat carries only reader/querent prose** plus that one failed-turn line.

- **Hidden lines.** The deal turn's `[drew a … spread; N cards face-down]` record and the frontend flip invite stay in `messages` (model continuity) but are never rendered. `isHiddenLine()` (tarot-view.js) is the shared predicate; `tarot-chat.js`'s reload replay skips the same lines.
- **`[State: …]` never reaches the querent.** `routes._build_spread_preamble` hands the model a private per-turn Phase 1 note; `tarot/state_echo.py` guarantees it: `StateEchoFilter` swallows a leading `[State: …]` per round in `agent.stream_chat`, and `scrub_state_echo` (called in routes) strips it from stored reader turns in incoming history (an echo in localStorage teaches the reader to repeat it). Pinned by `tests/test_tarot_state_echo.py`.
- The pre-reading `begin-hint` centres in the empty terminal (`#terminal:has(.begin-hint)::before{flex:0}` neutralises chat.css's bottom-anchoring spacer).

### 14a-ii. The cards: the outline hugs the picture, and a turned card turns at once

- **Outline hugs the picture**: the card takes HEIGHT and width from the image (`width:auto` + `justify-self:center`; image `height: var(--card-h); width:auto`) because the 78 scans run 0.5545 (`strength`) to 0.5837 (`the_tower`). `card_back.jpg` is cropped to **686x1200** (median, 0.5717) so a flip doesn't resize the outline; `#sig-card` keeps a box while empty via `aspect-ratio: 686 / 1200`.
- **A turned card paints face-up on the tap, before the turn commits.** The commit still waits for the reader to narrate (a dropped request must stay retryable; `nextPosition()` must not pass an unread card), but `flipCard` awaits the whole turn and the zoom is usually dismissed mid-reading. `paintFlipped()` (tarot-view.js) sets `data-flipped`/`data-next` + the reversed rotation on that element; `card.flipped` stays false; a failed turn calls `renderSpread()`, redrawing the back. Pinned by `test_a_turned_card_shows_its_face_before_the_turn_ends` / `test_a_failed_turn_puts_the_card_back`.

### 14b. Narration paces the typewriter

`tarot-voice.js`: AUDIBLE by default (localStorage `tarot.voice`), works for `session` AND
`guest_session`. The reader's turn is spoken via hosaka (voice `nicole`, kokoro, from the home GPU
box). `tarot-chat.js` holds text until audio starts (blinking cursor), then reveals on a
`charWeight` schedule normalised to the measured duration, self-correcting off `player.elapsed()`.
Both paces live in shared `web/typewriter.js` (`twAudio` with `leadMs`, `twGuess` at the reader's
1.25; see `.claude/rules/web.md` *Typewriter*, §18).

The ♪ button in `#spread-controls` is a real **ON/OFF**: off = nothing synthesized, no socket, reveal at 1.25, and `wantsDeferredOpening()` stops holding the opening for a gesture. Audio failure or not-yet-unlocked lands in the same place.

### 14b-ii. The mic, and the reader it must not hear

The `$` prompt is the control (`tarot-mic.js` over shared `voice-input.js`, a binding like `exec-mic.js`): one tap opens a continuous session, each finished utterance sends itself. Its `busy:` list drops sound during three moments: a reader turn streaming (`tarotReplyStreaming`), **the reader's own voice playing** (`tarotVoice.isSpeaking()`), a card zoomed (`tarotCardZoomed`). The narrator core clears `speaking` for a NON-queueing surface too (else it stays true forever on `/tarot`). `tarot:voice-idle` re-lights the dot; `tarot:reply-done` (live turn AND canned opening) re-arms the session on browsers that end recognition per utterance.

**The keyboard stays down during a session**: `focusInput()`, `_focusNow()`, `sendMsg()` check `tarotMicActive()` first (focusing the composer raises the keyboard, shrinking the viewport and the spread). `#input-prompt` is a `<span>`, so it must be in the first-gesture arm's control list in tarot-chat.js or `preventDefault()` eats the first tap.

### 14b-iii. The cursor is a box we draw

`tarot-cursor.js` lays one filled cell over the composer at the insertion point, with a dark copy of
the letter under it (owner rule, 2026-12-26). Safari has no CSS for the caret's shape, so the
browser's own line is made transparent instead. It returns (`line-caret` on `#msg-input`) while a
range is selected, because iOS tints the selection handles with `caret-color`. The blink is a timer:
an animation under the CRT pane repaints the whole pane every frame. `/mtg` and the Exec panel keep
the browser's line. Pinned by `tests/test_tarot_cursor.py`.

### 14c. Ambient music, and why the level is measured

`tarot-music.js`, ♫ toggle below reset. A looping track streamed lazily from `web/tarot-ambient.m4a` (gitignored, ~58MB — **the server holds the only copy**), fade-in 4s (`FADE_MS`) on first tap from a random point (desktop; iOS ignores `el.volume`). Loops via `el.loop=true` **plus** an `ended` handler that rewinds and replays (native loop can fail on a progressively-streamed m4a). No ducking.

**The bed level is baked into the file** (iOS makes `el.volume` read-only AND silences a WebAudio-routed element) and set by MEASURING dBFS, never by picking a multiplier. Shipping bake (`?v=3` in `TAROT_MUSIC_SRC`): source x 0.15 = **-31.8 dBFS mean / -16.2 dB peak**; the usable band is well under 10 dB. Re-bake from `~/tarot-ambient-0.15-orig.m4a`:

```bash
ffmpeg -i <master> -af volume=NdB -c:a aac -b:a 128k -movflags +faststart
ffmpeg -i <out> -af volumedetect -f null -   # verify
```

Then bump the `?v=` in `tarot-music.js` (hand bump; §13c doesn't reach JS-loaded assets).

### 14d. The opening turn is pre-generated

![Opening pre-generation and playback](../arch/14-opening-pregen.svg)

The reader's FIRST turn depends on nothing but the clock (an image of the room at this hour, a blank line, the first Phase 1 question). Generating it live cost an opus round-trip AND a (cold, ~4.6s vs 0.36s loaded) synth before the querent typed a word. So `TARGET_PER_HOUR = 10` openings per hour are generated ahead with narration already rendered; the page plays one at random for the CLIENT's hour.

| Piece | What |
|-------|------|
| `api/tarot/openings.py` | the store: `data/tarot_openings/index.json` + one `<id>.wav` per clip. Pure half (`pick_clip` / `clip_id_ok` / `shortfall`) takes the index as an argument (`tests/test_tarot_openings.py`) |
| `api/tarot/openings_gen.py` | generation + CLI (`stats` / `backfill` / `refresh` / `check`) |
| `api/tarot/voice_synth.py` | server-side synth, §4c (voice `nicole`, backend `kokoro`) |
| `GET /api/tarot/opening?hour=` | one random clip: `{clip:{id,text,dur,audio}}`, or `{clip:null}` |
| `GET /api/tarot/opening/<id>.wav` | the narration, `immutable` (id is content-unique) |
| `POST /api/tarot/warm` | load TTS models while the opening is read; 300s server cooldown (`WARM_COOLDOWN_S`), rate-limited |
| `web/tarot-opening.js` | `startOpeningTurn()`, the client half |

- **Hour is the client's** (`new Date().getHours()`). Id shape `h<HH>-<8 hex>` (`_CLIP_ID_RE`) is the whole traversal defence (it's a path component), validated before touching the filesystem.
- **Only the first turn is canned** (`!significator && !spread`); the other two openings answer state the clips don't know and stay live. **Every failure falls back to the live turn** (no clips, failed fetch, audio never lands).
- The canned turn is indistinguishable downstream: same `[opened /tarot; …]` marker, same `createTypewriter`, pushed as `{role:'assistant'}`.
- **Audio downloads during the hold**: prefetch starts when the clip JSON lands (page sits on "tap anywhere to begin"); the reveal waits at most `TAROT_CLIP_WAIT_MS` (5s), else types silently.
- **WAV, deliberately**: 16-bit mono 24 kHz (~48KB/s, 8-13s ≈ 400-600KB, cached forever). The container has no encoder (ffmpeg is HOST-only); adding one = new pinned dep + rebuild (the `httpx` outage, §1). 240 clips ≈ 150MB in a gitignored data dir.
- **Generation = ONE opus call per HOUR** (a batch converges less than ten single calls; no
  `temperature` — removed on opus 4.8, SDK `TypeError`/API 400). System prompt =
  `prompt.voice_preamble()` alone (~1.5K, no `cache_control`: §5). An off-shape variant (no blank
  line, not ending `?`, over `MAX_CHARS`=420, echoing the marker) is **dropped, not repaired**; the
  next top-up fills the gap.

```bash
docker compose exec api python -m tarot.openings_gen stats
docker compose exec api python -m tarot.openings_gen backfill        # idempotent
docker compose exec api python -m tarot.openings_gen refresh --n 1   # rotate the oldest
```

**When the home box is gone the page says so — after the opening has spoken.** The reader's voice is `nicole` on the home box; the droplet's piper only speaks `glados` (Exec's). `tarotVoice.probeHome()` (`GET /api/hosaka/health`, guest-safe) decides on load: skip the warm POST (a round-trip into a dead tunnel warms nothing), and once the opening finishes the status bar reads `[ reader voice offline — the reading continues in silence ]`. The note waits because a canned opening narrates from a FILE and speaks even with the box down. Wording is deliberately NOT `reader voice unavailable` (streamResponse's: a voice that tried and failed). A querent returning mid-reading has no opening, so the note goes up at once. `homeDown()` answers only after the probe returned.

### 14e. The nightly voice check

Narration fails **silently** (the page falls to the guessed-pace typewriter), so
`api/tarot/openings_loop.py` checks it at 05:45 ET (`RUN_AT`; after morning 4:30, graphify 5:00,
security 5:10, cc probe 5:20 — never contending on a 1967MB box). It's an **in-process asyncio loop,
not cron** (polls every 300s; lifespan-started in `main.py`; no image rebuild to change; off where
`GPU_MODE_TOKEN` is unset, as on the home box's dev mirror, since the home server refuses every call
without it) and writes `data/cron/YYYY-MM-DD__tarotvoice.log`, shown on `/debug` via `GET
/api/debug/cron`. **The log is the stamp** (`_due`: past 05:45 and today's log absent), so
`--reload` can't run it twice.

The probe is a real one-line synth through the querent's path (`voice_synth.probe`), judged with `gpu_mode_client.fetch_mode`:

| Reading | Meaning |
|---------|---------|
| `OK first_audio=…` | the voice answered |
| `OK SLOW …` | answered, but first audio over `SLOW_MS` (2500ms) on a box that should be warm |
| `voice unreachable (mode=gone)` | the box didn't answer at all: asleep, off, or tunnel down |
| `FAIL (mode=…)` | the box answered but its voice did not: a real fault in every mode, since nicole stays loaded in all of them |

The same pass tops every hour back up to ten (`openings_gen.backfill`), skipped when there's no voice to render with.

History: [ARCHAEOLOGY.md §14](../archaeology/14-tarot.md).

### 14f. A failed turn is void; a reading always resumes

Owner rule, 2026-12-07: a reading resumes whenever it can (Reset is the visitor's way out), and the
owner's own readings are saved on the server. Pinned by `tests/test_tarot_recovery.py` (WebKit) and `tests/test_tarot_journal.py`, `tests/test_tarot_agent.py`.

- **Errors are events, never prose.** `agent.stream_chat` sends `{type:"error", detail}`; it used to send `[error: …]` as a TEXT delta, which the page typed, the reader SAID, `messages` kept as the reader's words, and `flipCard` counted as a read card. A round that fails before any text is retried twice (1.5s, 4s): Opus's mid-stream `overloaded_error` is not covered by the SDK's request retries. A round that already streamed text is not retried.
- **The page voids a failed turn.** `readTurn` (tarot-stream.js) throws on an `error` event, a stream that ends without `done`, a non-200, or `TAROT_IDLE_MS` (45s) with no byte (the SDK's own timeout was 10 minutes of a blinking cursor with typing and Reset locked). The bubble is removed, nothing is saved, and `showTurnFailed()` (tarot-view.js) puts "the reader lost the thread (reason) [ try again ]" in the scrollback. `autoTrigger` takes its event marker back off `messages` on failure, so a retried card turn sends `[turned …]` once.
- **Always resume.** The load used to wipe the history of a reading with no Significator yet, so a reload mid-interview (Safari does it to a background tab) started over. Now: no history → an opening (`openingMarker`); history ending on the reader → wait; history ending on the querent → `resumePendingTurn()` asks again (held for the first gesture when the voice needs one, `firstGestureGate`). A typed message is persisted BEFORE its reply for exactly this.
- **Owner journal.** `persistReading()` writes localStorage and, debounced 1s, `POST /api/tarot/save {id, closed, …}`; the server (owner cookie only) replaces the copy with the same `id`, under `_SAVE_LOCK`. Reset saves `closed:true` and mints a new id. `GET /api/tarot/resume` returns the owner's newest unclosed reading, used only when the browser holds nothing (another device, or Safari's 7-day storage purge). Readings saved before ids existed are never resumed.

### 14g. The reader speaks while the reply is still being written

Owner decision, 2026-12-07: speak in segments while the reply streams, provided a test shows no
glitches. Measured the same day on a real High Priestess turn (real Opus, real kokoro, headless browser, a one-off probe script): first spoken word **2.3s** in Chromium and **3.4s** in WebKit, against **5.4s** for the whole-reply path, and **zero gaps** between segments across 3 runs (4 to 5 segments each). The whole-reply path waited for the full reply, then synthesized it all.

- **Cutting** (`speechCutter`, web/speech-series.js, shared with the Exec panel, §18a-iii): a
  segment ends at sentence punctuation (plus closing quote/bracket/marker) or a blank line, and only
  once more text follows it, so the LAST sentence always waits for the stream's end. That is what
  keeps a deal turn's flip invite unspoken: `stripDealInvite` runs on the final text before the held
  tail is pushed. The first segment waits for 40 chars.
- **There is no thinking to shorten** (measured 2026-12-26, 36 calls over four kinds of turn): the
  reader runs without extended thinking, so its first word comes at 0.9s and its first full sentence
  at 1.7s at every effort level (high 0.91/1.66, medium 0.88/1.75, low 0.90/1.69). Left at the
  default. Kokoro then starts in 0.5s.
- **Speaking** (`series()`, voice-narrator.js): one segment in flight at a time, the next sent on the previous `{end}` (the proxy cuts an upstream that is still generating, `routes_tts._ws_dispatch`); everything queued meanwhile is merged into one request (each request pays the upstream's start-up). `player.speak({append:true})` (hosaka-audio.js) keeps the playhead, so segments play back to back; `onSchedule(at, dur)` reports each chunk on the audio clock. The speaking flag (the mic's mute) drops when the last scheduled chunk has played.
- **Revealing** (`twSeries`): each segment maps its text slice onto its own chunk span; within it, the usual weighted pace; text not yet in a playing segment stays hidden. A segment with no audio after 12s, or drained audio and no new chunk for 2.5s, ends at the guessed pace, like `twAudio`.
- **Only for a live, unheld turn.** A held turn (the opening, a resumed turn) keeps the whole-reply path: its text is all there before the gesture.
- **A turned Major is looked up before the model's turn** (`tarot/prefetch.py`): the server appends the `lookup_card_meaning` call and its result as a finished tool round, so the reading is one model round instead of two, with no pause mid-speech while the second round starts. Card-turn replies finished in 4.2 to 5.0s, down from 5.5 to 7.1s.

