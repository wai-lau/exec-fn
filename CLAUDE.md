# exec-fn

Executive-function scaffolding for Wai. Claude runs planning pipeline.

---

## RULES — READ FIRST

**TWO CONTEXTS — know which you are before deploying:**
- **Droplet claude** — cwd is `/exec-fn` on the server (hostname `main`). You ARE the live working
  tree: edit files in place and they go live (see *Live edits*). No SSH, no `git pull`, no `reset`.
  Commit + push to origin. **NEVER `git reset --hard`** — it would discard your own uncommitted
  edits.
- **Local claude** — cwd is `~/src/exec-fn` on the home box (WSL). You edit a dev MIRROR; nothing is
  live until you commit + push + deploy to the droplet over SSH (the `deploy` skill).

**Live edits (droplet claude, editing `/exec-fn` directly):**
- *Templates/static* are live on next page load — `api/templates/` read per request via `_tmpl()`;
  `web/index.html` per request via `_index_pages()` (mtime-cached); `web/` served directly by
  FastAPI. No restart.
- *Python* is live too — `./api` is volume-mounted to `/app` and uvicorn runs `--reload`, so editing
  any `api/*.py` auto-reloads the worker. No `docker cp`, no rebuild. **The site does not answer
  for about 9 s, 12 to 15 s under load (measured 2026-12-22): batch Python edits, and make none
  while a commit runs, since its tests use the live site.** (If `--reload` misses a change:
  `docker compose restart api`.)

**EXEC-FN OWNS EVERY LINT, HOOK AND CHECK.** `apps/*` and `claude-box` carry only the shim
`scripts/pre-commit` (= `scripts/subrepo-pre-commit`; `nightfall-incident/scripts/pre-commit` is its
own ESLint/stylelint gate, NOT the shim): in a submodule it runs this repo's hook; cloned alone it
sparse-pulls just `scripts/tooling-paths.txt` into a gitignored `.exec-fn/`. Change checks HERE.
**ARCHITECTURE.md §1e**.

**APP SUBMODULES (`apps/<name>`)** mirror the parent layout (`api/`, `api/templates/`, `web/`,
`tests/`); `api/app_paths.py` + the `"/"` static mount + `pages._tmpl` search the parent first, then
`apps/*`. Commit INSIDE the app; the push hook pushes it and bumps the parent's pointer.
**ARCHITECTURE.md §1e**.

**Deploy yourself (local claude): push, then the `deploy` skill** — a deterministic reset over SSH
(`scripts/deploy.sh`), never `git pull`/`git stash` on the droplet. The owner wants code changes
pushed live this way (confirmed after weighing the outage risk); don't hand the command back. `git
stash` is blocked by a hook; `graphify-out/` is gitignored (never commit it). **ARCHITECTURE.md §1,
§1e**.

**PYTHON DEPS ARE LOCKED.** Edit `api/requirements.in` (the direct deps, hand-edited), run `bash
scripts/lock-requirements.sh` to regenerate the full `requirements.txt` lock, then **rebuild and
check a route** — a resolve verifies nothing. Anything `api/` imports by name gets its own `.in`
line (an unpinned rebuild dropped `httpx` → 502 on every route, 2026-09-17). Both `httpx` and
`httpx2` are in the lock on purpose — don't remove either. **ARCHITECTURE.md §1**.

**COMMIT after each discrete fix.** Don't batch.

**SECURITY HEADERS** on every response (`api/security_headers.py`: HSTS, `X-Frame-Options:
SAMEORIGIN`, nosniff); noodle's vote page adds a strict CSP, which the browser-test harness strips
except in `test_noodle_browser_csp.py`. **ARCHITECTURE.md §20a, noodle §21m**.

**TESTS SKIP RATE LIMITS**: the suite sends `x-ratelimit-exempt` (token from `API_KEY`,
`auth.rate_exempt`); every per-IP limiter honours it, so test runs never fail on a limiter.
`conftest.py` header, `api/auth.py`.

**PRE-COMMIT HOOK** (`scripts/pre-commit`; `.git/hooks/pre-commit` symlinks to it — `bash
scripts/install-hooks.sh` on a fresh clone, `bash scripts/pre-commit` by hand). Every check is gated
on what is staged; the list and what each catches: **ARCHITECTURE.md §13**. **Adding a colour,
alpha, shadow or z-index is deliberate**: make the change, eyeball it on `/UI`, then `python3
scripts/lint-colors.py --update` (or `lint-scale.py --update`) and commit the baseline. Snap onto
the scale with `python3 scripts/scale-codemod.py [file...]` / `--write`.

**CLAUDE-CODE GUARDS** (`.claude/hooks/`, registered in `.claude/settings.json`; every one **fails
open** except `session-start.sh`, web sandbox only). `docs-commit-guard.sh` blocks a commit through
Claude Code that stages `api/*.py`/templates without a docs file (CLAUDE.md, `.claude/rules/`,
ARCHITECTURE.md, ARCHAEOLOGY.md, `docs/`); update the docs or put `[skip-docs]` in the message. The
rest (stash guard, push after commit, deploy health check, nightfall build guards, session context)
and why: **ARCHITECTURE.md §13**.

**`?v=` IS FILLED IN AT SERVE TIME** with the file's content hash (`api/asset_version.py`, every
HTML response) — write `?v=1` on a new reference, never bump one. A file named inside `web/*.js` or
`web/*.css` carries its real hash; `tests/test_asset_version.py` names the one to put in.
**ARCHITECTURE.md §13c**.

**THE INSTRUCTION FILES ARE AN INDEX.** When routes, pipelines, data files, schemas or naming
change, add ONE short line + a pointer to the ARCHITECTURE.md section, in the file that loads for
that path (table below). Measurements, traps, tuning values and incident stories go in
ARCHITECTURE.md / ARCHAEOLOGY.md. Pre-commit blocks CLAUDE.md or any `.claude/rules/*.md` over
**25,000 chars**.

**NO INLINE JS/CSS in templates; 500-line cap on every text file in exec-fn, docs included
(`.py`/`.js` only in other repos); 100-line per-function cap on staged `web/*.js`.** Extract to
`web/<page>.{js,css}` (a one-liner handler may stay inline); split an oversized file on a real seam
— modules, or same-global-scope files loaded in order. Enforced by pre-commit. Existing splits:
**ARCHITECTURE.md §13**.

---

## System overview

| Layer | What |
|-------|------|
| Droplet | DigitalOcean NYC1, `wai-lau.net` |
| nginx | Bare-metal, SSL termination, proxies → port 8080 |
| FastAPI | All routes + API endpoints (`api/main.py`) |
| Docker | Single container, `TZ=America/New_York` set in compose |
| Cron | Inside container — fires `POST /api/morning` at 4:30 AM ET |

**When testing TTS, switch the GPU to `homo` first** (`POST /api/hosaka/mode {"action":"homo"}`) — on `idle` the models load on demand and first-byte latency is ~4.6s of cold load, which reads as broken and hides the real number; loaded it is **0.36s** (measured 2026-09-10, nicole/kokoro). From a box that was fully OFF the first synth is worse still: **10.3s** to first audio, with the next two at 704ms / 433ms (measured 2026-09-20).

Models: `claude-opus-4-8` for reasoning, chat, voice, and the nudge graph; `claude-haiku-4-5` for
two cheap classification calls — NL date-parse (`card_llm.parse_date_natural`) and gcal event
batch-classify (`gcal._haiku_classify_batch`). Auth: `ANTHROPIC_API_KEY` in `.env` — these are
pay-per-token API calls, NOT a Claude subscription.

**Prompt caching** (`cache_control: ephemeral`, 5-min TTL) on the static system prefixes of **Tarot**, **MTG** and **Exec chat**. **Opus will not cache a prefix under 4096 tokens — silently.** Rule when editing any of them: the marker goes on a byte-stable block, anything per-turn goes elsewhere. Call sites + token counts: **ARCHITECTURE.md §5**.

---

## File map

The file/symbol map now lives in the knowledge graph (built with `/graphify`): open `graphify-out/graph.html` in a browser, or read `graphify-out/GRAPH_REPORT.md`. Regenerate after structural changes with `/graphify`.

## Terminology

| Term | Meaning |
|------|---------|
| R&D | Main board — all cards (`rd.json`) |
| r&d column | Upcoming ideas/backlog — card added here by default |
| hq column | Active working set |
| archives column | Completed tasks |
| exile column | Won't-do tasks |
| HQ | 7-day planning view — assigns `scheduled_day` to cards. Today (timeline) is a tall column on the LEFT; the other 6 days are full-width **rows** stacked to its right (`dayRowHtml`), each with a vertical-text day-label spine and cards flowing horizontally (`.hq-list-row`, ≥3 cards visible per row, `--fs-2xs` text) |
| scheduled_day | ISO date field on a card indicating which day it's planned for |
| recur_type | Recurrence type; when archived, clone auto-created with advanced due_date |
| reader / querent | Tarot terminology: reader = AI; querent = human |
| Significator | Court card chosen by the reader during Phase 1 to represent the querent; removed from deck before draw |
| frame | Tarot Three-Card frame: `past_present_future` or `situation_obstacle_advice`; relabels position UI |

---

## Where the rest lives

| What | Where | Loads |
|---|---|---|
| Web app: pages, chat surfaces, the voice, typewriter | `.claude/rules/web.md` | on `web/`, templates, routes |
| Cards, nudge loop, morning pipeline | `.claude/rules/api.md` | on `api/` |
| Exec chat tools, monitor, Discord bridge | `.claude/rules/exec.md` | on Exec files |
| Tarot reading flow and tools | `.claude/rules/tarot.md` | on tarot files |
| Cron, Docker volumes, the droplet | `.claude/rules/ops.md` | on scripts, image, compose |
| Deploying to the droplet | the `deploy` skill (`.claude/skills/deploy/`) | when used |
| Every page, one line each | `docs/reference/pages.md` | on demand |
| Every API route, one line each | `docs/reference/api-endpoints.md` | on demand |
| Design, measurements, traps | `ARCHITECTURE.md`, `docs/architecture/` | on demand |
| History, fixed bugs | `ARCHAEOLOGY.md`, `docs/archaeology/` | on demand |
