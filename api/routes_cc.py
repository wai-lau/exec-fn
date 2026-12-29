"""Owner-only routes fronting the sandboxed Claude Code sidecar -- the agent the
Exec panel runs on. (They were the /cc page's until it folded into the panel on
2026-09-29; the page is gone, the /api/cc/* paths stay.)

OWNER-ONLY IS LOAD-BEARING, and more so than on any other route here. The
sidecar hands whoever reaches it a shell with Write and Bash inside
/srv/cc-sandbox, and it spends the subscription's per-account rate budget. It
sits on `protected` (full session cookie) and must never move to
`guest_protected` -- there is no per-caller scoping that would make a guest tier
safe, the way gamesave_store made /nightfall's slots safe.

Sidecar transport, sandboxing and the one-time login live in
/exec-fn/claude-box/README.md."""

import asyncio
import json
import time

from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse

import cc_client
import cc_title
import exec_context
import exec_panel
from helpers import DATA_DIR
from nudge import clear_awaiting_focused
from routers import protected

# The sidecar reads the whole body into memory before parsing; clamp here too so
# an oversized request is a clean 4xx from us rather than a truncated stream from
# it. Images ride in the same body, which is why the ceiling is megabytes: the
# page downscales a paste to ~1568px first (Claude downsamples above that
# anyway), so a phone photo arrives ~200KB and these are guards, not the norm.
_MAX_PROMPT = 32_000
_MAX_IMAGES = 4
_MAX_IMAGE_B64 = 5 * 1024 * 1024
# Dropped non-image files (written into the sandbox by claude-box/uploads.mjs).
# Base64 lengths. The TOTAL cap keeps the whole body under the sidecar's 24MB
# readBody limit and nginx's 25m.
_MAX_FILES = 4
_MAX_FILE_B64 = 6 * 1024 * 1024
_MAX_ATTACH_B64 = 20 * 1024 * 1024


@protected.get("/api/cc/health")
async def cc_health():
    return JSONResponse(await cc_client.health())


@protected.get("/api/cc/sessions")
async def cc_sessions():
    """Past conversations, newest first, for the `/list` picker.

    The SDK's own title for a session is usually its opening prompt, so a
    rolling haiku title is preferred wherever one has already been generated --
    read from the cache only, since a list of forty rows must not fire forty
    haiku calls to name itself.
    """
    data = await cc_client.sessions()
    for row in data.get("sessions") or []:
        better = cc_title.cached_title(row.get("id") or "")
        if better:
            row["title"] = better
    return JSONResponse(data)


@protected.post("/api/cc/resume")
async def cc_resume(request: Request):
    """Switch the thread to an existing conversation."""
    body = await request.json()
    sid = (body or {}).get("sessionId") or ""
    return JSONResponse(await cc_client.resume(sid))


@protected.get("/api/cc/title")
async def cc_conversation_title():
    """A rolling title for the status bar.

    The sidecar's own `summary` is the SDK's, and on a live conversation that is
    usually just the opening prompt -- which is what the bar was showing back,
    verbatim. So the transcript is summarised by haiku instead (`cc_title`,
    mirroring Wai's terminal recap hook), and the SDK's value is used only when
    it is a deliberate rename or when generation is unavailable.
    """
    info = await cc_client.title()
    hist = await cc_client.history()
    # The handler is NOT named cc_title: a route function with the module's name
    # rebinds it at module scope, and `cc_title.rolling_title` then resolves to
    # an attribute of the function object.
    rolling = await cc_title.rolling_title(
        info.get("sessionId") or "", hist.get("messages") or []
    )
    return JSONResponse({
        "sessionId": info.get("sessionId"),
        "title": rolling or info.get("title"),
    })


# Row 2 of Wai's terminal status line, written by that script itself
# (~/.claude/statusline-command.sh) on every render: the session count, the
# pace-cap snooze, the 5h/7d windows and credits. While it is fresh it is the
# source -- the panel shows what the terminal shows. Older than this and only
# the snooze (an expiry time) still holds; the windows fall back to the
# sidecar's own fetch.
_TERM_STATUS_FRESH_S = 180


def _term_status() -> dict:
    try:
        raw = json.loads((DATA_DIR / "term_status.json").read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    snooze = raw.get("snooze_until")
    if isinstance(snooze, int) and snooze > time.time():
        out["snoozeUntil"] = snooze
    at = raw.get("at")
    if not (isinstance(at, int) and time.time() - at < _TERM_STATUS_FRESH_S):
        return out
    if isinstance(raw.get("alts"), int):
        out["alts"] = raw["alts"]
    for k in ("five_hour", "seven_day"):
        if isinstance(raw.get(k), dict) and raw[k].get("pct") is not None:
            out[k] = raw[k]
    if "five_hour" in out or "seven_day" in out:
        out["ok"] = True
        out["credits"] = raw.get("credits")
    return out


@protected.get("/api/cc/limits")
async def cc_limits():
    """The status bar's numbers: row 2 of the terminal status line while the
    terminal is writing it (`_term_status`), else the sidecar's own usage
    windows and credits. Owner-only like the rest of /cc — it reports how
    much of Wai's own plan is spent."""
    data = dict(await cc_client.limits())
    data.update(_term_status())
    return JSONResponse(data)


@protected.get("/api/cc/history")
async def cc_history():
    """The ongoing conversation. /cc is ONE continuing thread — the session id
    lives on the sidecar, not the page, so a reload resumes rather than starting
    over (it used to start over every single load)."""
    return JSONResponse(await cc_client.history())


@protected.get("/api/cc/exec-history")
async def exec_history():
    """The Exec panel's replay: the /cc thread with nudges and monitor comments
    interleaved by time (exec_panel.py). Owner-only like the thread it reads."""
    return JSONResponse(await exec_panel.merged_history())


# ── the Pi away from home ─────────────────────────────────────────────────────
# A text typed on the Pi while it is not known to be on the home network (owner rule, 2026-12-29:
# from there nothing dangerous and nothing sensitive, enforced by code). bin/exec-chat of the
# monitoring project picks the path. Own paths, not a field in the body: a server that does not
# know them answers 404 instead of running the turn with every tool. What a limited turn can do:
# claude-box/limited.mjs.

@protected.post("/api/cc/away/warm")
async def cc_warm_away():
    return JSONResponse(await cc_client.warm(limited=True))


@protected.post("/api/cc/away/query")
async def cc_query_away(request: Request):
    """Like /api/cc/query, for words only: {prompt}."""
    body = await request.json()
    prompt = str(body.get("prompt") or "").strip()
    if body.get("images") or body.get("files"):
        return JSONResponse({"error": "words only from here"}, status_code=403)
    if not prompt:
        return JSONResponse({"error": "prompt required"}, status_code=400)
    if len(prompt) > _MAX_PROMPT:
        return JSONResponse({"error": "prompt too long"}, status_code=413)
    return await _run(prompt, [], [], limited=True)


@protected.post("/api/cc/new")
async def cc_new():
    return JSONResponse(await cc_client.new_conversation())


@protected.post("/api/cc/warm")
async def cc_warm():
    """The panel opened: start the agent's process before the message comes, so
    the first one does not wait for it (web/exec-bubble.js)."""
    return JSONResponse(await cc_client.warm())


@protected.post("/api/cc/interrupt")
async def cc_interrupt():
    """Stop the run in flight. Closing the stream no longer does: a run
    outlives a dropped connection (the phone backgrounding the page), so the
    panel's send-to-interrupt asks for it here (web/exec-interrupt.js)."""
    return JSONResponse(await cc_client.interrupt())


async def _answer_open_step(prompt: str) -> None:
    """Any message to Exec is a reply to the open nudge: the step is asked about again later. A
    board that cannot be saved must not lose the message."""
    try:
        await asyncio.to_thread(clear_awaiting_focused, prompt)
    except Exception as e:
        print(f"[nudge] could not restart the step's timer: {type(e).__name__}: {e}")


@protected.post("/api/cc/query")
async def cc_query(request: Request):
    body = await request.json()
    prompt = (body.get("prompt") or "").strip()
    images = body.get("images") or []
    if not isinstance(images, list):
        images = []
    files = body.get("files") or []
    if not isinstance(files, list):
        files = []
    # An image or a file with no words is a legitimate message ("what is
    # this?"), so the emptiness check is on all three, not on the text alone.
    if not prompt and not images and not files:
        return JSONResponse({"error": "prompt, image or file required"}, status_code=400)
    if len(files) > _MAX_FILES:
        return JSONResponse({"error": f"at most {_MAX_FILES} files"}, status_code=413)
    if any(len((f or {}).get("data") or "") > _MAX_FILE_B64 for f in files):
        return JSONResponse({"error": "file too large"}, status_code=413)
    attached = sum(len((x or {}).get("data") or "") for x in images + files)
    if attached > _MAX_ATTACH_B64:
        return JSONResponse({"error": "attachments too large"}, status_code=413)
    if len(prompt) > _MAX_PROMPT:
        return JSONResponse({"error": "prompt too long"}, status_code=413)
    if len(images) > _MAX_IMAGES:
        return JSONResponse({"error": f"at most {_MAX_IMAGES} images"}, status_code=413)
    if any(len((im or {}).get("data") or "") > _MAX_IMAGE_B64 for im in images):
        return JSONResponse({"error": "image too large"}, status_code=413)
    return await _run(prompt, images, files)


async def _run(prompt: str, images: list, files: list, limited: bool = False) -> StreamingResponse:
    await _answer_open_step(prompt)     # before wrap, which shows the agent the step's state
    # The agent is Exec: it needs the board as it is NOW, every turn. The
    # length check above is on Wai's words only; the block is ours.
    prompt = await exec_context.wrap(prompt, limited)
    return StreamingResponse(
        cc_client.stream_query(prompt, images, files, limited),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            # nginx buffers proxied responses by default, which would hold the
            # whole agent run and deliver it at the end -- the stream is the
            # entire point of the page.
            "X-Accel-Buffering": "no",
        },
    )
