## 7. `/cc` — the Exec panel's agent

Current design: [ARCHITECTURE.md §7](../architecture/07-cc-exec-agent.md). **The sidecar-side history** (full-agent decision, the connector finding, denylist → allowlist, `/etc` binds, the hangup listener on `req`, titler scratch sessions, the session pointer) moved to `claude-box/ARCHAEOLOGY.md` on 2026-10-14. What stays here is the page / panel side.

**A tool call is ONE line, and its output folds under it** (2026-09-13; `web/cc-toolout.js`, now `web/exec-toolout.js`). The line clips with an ellipsis (`white-space: nowrap`) — a url or a bash command routinely wrapped to three rows, and a turn with four fetches was a wall of addresses with the answer somewhere past it. The result renders collapsed (`hidden`); tapping the line reveals it and flips the gutter marker `+` → `-`. **The whole row is the hit target, not the marker glyph** — a 1ch pseudo-element is not a thumb, and this page is driven from a phone. Open, the block is capped at `max-height: 20lh` and scrolls inside itself: `lh` is 20 of the block's OWN lines, which is what the cap is about, where the `12rem` it replaced was a different number of lines at every font size.

**Every tool line expands to something** (fixed 2026-09-15). An empty result used to render nothing at all, which left the line without its fold class or click handler: tapping it did nothing, and nothing distinguished an empty result from a broken page — how WebFetch got reported as unexpandable. Empty now folds as `[ no output ]`, and the end-of-turn pass (and the interrupt path) folds `[ no result returned ]` under any call still waiting. (The sidecar half — `resultText()` handling the web tools' structured blocks — is in `claude-box/ARCHAEOLOGY.md`.)

**Text that resumes after a tool call opens its OWN bubble.** `dropIfEmpty` used to drop the
assistant bubble only when it was still empty; a bubble that already held prose stayed open, so the
model's next message was appended to the same `fullText` with nothing between them and rendered
ABOVE the tool line it came after. The join is invisible in the output — it reads as a missing
space after a period (`…real numbers.**Book club coaching:**`, reported 2026-09-15). The bubble is
now settled (markdown pass + SVG swap) and closed, the reveal state replaced with a fresh object (a
cancelled typer never calls `onDone`, so leaving the old `typing` promise would hang the settle
pass), and the receipt hangs on the last settled body when a turn ends on a tool. Pinned in
`tests/test_exec_panel_stream_browser.py` (was `test_cc_stream_browser.py`, removed with the page).

**`dropIfEmpty()` must be idempotent** (fix landed in `0de197a`, whose message covers only the CRT work). It nulls `div`, and a turn routinely fires several drops in a row — the archive tools list then read, so `tool`, `tool_result`, `tool` — at which point the second call ran `div.remove()` on null and the whole turn died with `null is not an object (evaluating 'div.remove')`, taking the reply that was still streaming behind it. It now returns early when `div` is already gone. Pinned by driving a real two-tool turn in WebKit: 2 tool lines, 1 assistant reply, zero console errors.

**The status bar's rows** (2026-09-11): the two rows were merged onto one and split back the same day — on a phone the metrics are a fixed ~330px of the 430 available, so a single row truncated the title to almost nothing. On its own line the band got the full width and the metric colours survived (white, mint and cyan are illegible on a bright band). The band itself was dropped 2026-09-30 and the bar moved into the panel (ARCHITECTURE §7h). The model is no longer shown at all — it is still tracked, since it decides which context window `ctx%` is measured against.

**The SDK's own `summary` was tried first for titles and is NOT enough**: on a live conversation it is usually just the opening prompt, so the bar showed the first thing typed back, verbatim. The good titles in Wai's terminal come from her own recap hook (`~/.claude/hooks/session-recap-gen.js`), which asks haiku for a 3-6 word rolling title every few prompts — `cc_title.py` mirrors it.

**`dropIfEmpty`-adjacent stale claim, corrected 2026-10-14:** older docs said `[x]` in the panel "ends the conversation". It never did in the panel — `#exec-ph-close` closes the panel; `/new` ends a conversation.

**"No voice OUTPUT on /cc yet"** was true until 2026-09-20; voice now narrates replies in Exec's glados voice over the shared narrator stack (CLAUDE.md § The voice). Kept only as a note that the line no longer applies.

**Status bar → the terminal's row 2 (2026-11-18).** Owner request: move the Exec chat status bar under the input bar and show the second row of the terminal status line (without folder and user). It had been five equal columns at the panel's TOP — ctx, base, 5h, reset, 7d — each with a pill gauge (`.cs-bar`, `execSeg`, `execBurned`, which gauged how much of the 5h window had burned so every bar meant "more filled = less left"). The gauges went with it; the terminal has none. The pace cap, snooze, credits and alts were new; the last two needed host-side sources because the sidecar sandbox stays sealed. A per-minute host cron (`scripts/term-status.sh`) was the first try; installing a system cron file was refused, and Wai's screenshot showed the panel with only the snooze and base while the sidecar's usage call 429'd. The terminal status line now writes every row-2 figure itself, so the two cannot disagree, and the script was removed.

### Moved out of ARCHITECTURE.md (2026-10-15 pass)

- **Busy wait (2026-09-29).** Measured: two sends 1s apart → first done in 14.1s, second `waiting` then done at 20.0s. Before this a busy sidecar answered `busy` at once and Wai had to notice and resend.
- **Board cost (measured 2026-09-28).** The `<exec-context>` block is ~17.2K chars (~4.3K tokens); board 8.2K (80 ideas = 6.2K), the rest mostly KNOWN CONTEXT; re-sent every user turn, accumulates until the 4:30 new-chat or compaction.
- **`LENGTH` rule (2026-09-29).** Measured: a yes/no in 41 words, "what should I focus on" in 66. Exec's prompt is one source so the panel and the old `/cc` could never drift.
- **Two-pass guard off the panel path (probed 2026-09-28).** It existed because chat.json flattened tool calls out of history and a single pass learned to say "Added X" without calling anything. The SDK transcript keeps real tool_use/tool_result pairs; two action turns made 1 and 3 real `mcp__exec__*` calls and the board matched. `chat_passes.py` stays for Discord inbound until phase 4. Gone from the panel: the client-held `messages`/`stage`, and `?exec=open` re-sending a trailing user message.
- **§7c idempotence.** A second drop on an already-gone bubble once killed the turn with `null.remove()`.
- **§7e history.** The agent became Exec in phase 2 (2026-09-28); the panel moved onto the sidecar in phase 3 (2026-09-28).
- **§7g folded 2026-09-29.** Once the panel ran on the sidecar the two were one agent behind two doors and Wai asked for one door. `/cc` (page, template, nav `✦`, `web/cc*.{js,css}`, `tests/test_cc_stream_browser.py`) removed; the code was renamed into the panel's `exec-*` family. Dropped files (was `exec-images`) verified live 2026-10-01. The `[ N turns ]` footnote was dropped 2026-10-07. Sidecar files probed: `/context /cost /usage /compact /model` 2026-09-11.
- **§7h.** Metrics-only since 2026-09-30 (title band dropped).
- **§7j.** Before 2026-10-14 the page's interrupt WAS the hangup; interrupting became an explicit request when runs began to outlive their caller. A few hundred ms of round trips with the user's text appearing nowhere read as a dropped keystroke, hence the user line lands first.
- **§7k (2026-10-14).** Owner rule: a reply keeps generating when the Exec chat is minimized or closed; audio may stop. The route was probed live (anonymous 401, owner `{ok, stopped:false}`); end-to-end against a live subscription run needs a message in Wai's real thread and was not done.
- **§7k-bis first-cut bugs.** `onresult` iterated `e.results` with `for...of` but Safari's `SpeechRecognitionResultList` is array-LIKE with no iterator; the `.mic` span was eaten by the first-gesture keyboard arm's `preventDefault`; a pulsing prompt under `.cyber-blur`/`.cyber-crt` re-fired both backdrop readbacks every frame (shipped once; reported as the page freezing; the old `/cc` page froze in voice mode the same way). Pinned by `test_a_pause_mid_sentence_does_not_send_half_of_it`. `/cc`'s binding `cc-mic.js` went with the page.


