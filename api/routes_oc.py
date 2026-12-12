"""/oc: drive opencode on Wai's desktop from the phone (owner-only).

Everything here is on `protected`: opencode runs with Wai's desktop shell
behind it, so reaching these routes is reaching that shell. Never move a
route to guest_protected. Pinned by tests/test_oc_routes.py.
Client + topology: oc_client.py. ARCHITECTURE.md §20 (/oc)."""
import json
import time
from pathlib import Path

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

import oc_client
from pages import _render_page, _tmpl
from routers import protected

_MAX_PROMPT = 32_000
# The session /oc is attached to, shared by every device (Claude Code's remote
# control follows one session, not one per browser). Gitignored data dir.
_ATTACHED = Path(__file__).resolve().parent / "data" / "oc_attached.json"
# One line per /api/oc/chat turn (never the prompt): how long, how many frames,
# how it ended. Evidence for "the page showed nothing" (2026-12-12: the replies
# had landed in opencode, so the break was between here and the phone).
_TURN_LOG = _ATTACHED.with_name("oc_turns.log")
_TURN_LOG_MAX = 256_000


def _read_attached() -> str:
    try:
        sid = json.loads(_ATTACHED.read_text()).get("id") or ""
    except (OSError, ValueError, AttributeError):
        return ""
    return sid if oc_client.valid_id(sid) else ""


def _log_turn(kind: str, sid: str | None, secs: float, frames: int, end: str) -> None:
    try:
        if _TURN_LOG.exists() and _TURN_LOG.stat().st_size > _TURN_LOG_MAX:
            _TURN_LOG.replace(_TURN_LOG.with_suffix(".log.1"))
        with _TURN_LOG.open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {kind} session={sid or 'new'} "
                    f"secs={secs:.0f} frames={frames} end={end}\n")
    except OSError:
        pass  # the log is evidence, never a reason to fail a turn


async def _logged_turn(sid: str | None, frames, kind: str = "chat"):
    """Pass frames through; log the turn when it ends, however it ends."""
    t0, n, end = time.monotonic(), 0, "done"
    try:
        async for frame in frames:
            n += 1
            if b'"type": "error"' in frame:
                end = "error"
            yield frame
    except BaseException:  # GeneratorExit / CancelledError: the client left
        end = "client gone"
        raise
    finally:
        _log_turn(kind, sid, time.monotonic() - t0, n, end)


@protected.get("/oc", response_class=HTMLResponse)
async def oc_page():
    return _render_page("oc", _tmpl("oc.html"))


@protected.get("/api/oc/health")
async def oc_health():
    return await oc_client.health()


@protected.get("/api/oc/sessions")
async def oc_sessions():
    try:
        return await oc_client.sessions()
    except httpx.HTTPError:
        return JSONResponse({"detail": "desktop offline"}, status_code=503)


@protected.get("/api/oc/history")
async def oc_history(session: str):
    if not oc_client.valid_id(session):
        raise HTTPException(400, "bad session id")
    try:
        return await oc_client.history(session)
    except httpx.HTTPStatusError as e:
        return JSONResponse({"detail": "unknown session"}, status_code=e.response.status_code)
    except httpx.HTTPError:
        return JSONResponse({"detail": "desktop offline"}, status_code=503)


@protected.get("/api/oc/status")
async def oc_status(session: str):
    if not oc_client.valid_id(session):
        raise HTTPException(400, "bad session id")
    try:
        return {"busy": await oc_client.busy(session)}
    except httpx.HTTPError:
        return JSONResponse({"detail": "desktop offline"}, status_code=503)


@protected.get("/api/oc/follow")
async def oc_follow(session: str):
    """SSE: rejoin a turn already running in this session (see follow_turn)."""
    if not oc_client.valid_id(session):
        raise HTTPException(400, "bad session id")
    return StreamingResponse(
        _logged_turn(session, oc_client.follow_turn(session), kind="follow"),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@protected.get("/api/oc/attached")
async def oc_attached():
    return {"id": _read_attached()}


@protected.post("/api/oc/attached")
async def oc_attach(request: Request):
    """Attach to a session id, or detach with an empty/null one."""
    body = await request.json()
    sid = str((body or {}).get("session_id") or "")
    if sid and not oc_client.valid_id(sid):
        raise HTTPException(400, "bad session id")
    tmp = _ATTACHED.with_suffix(".tmp")
    tmp.write_text(json.dumps({"id": sid}))
    tmp.replace(_ATTACHED)
    return {"id": sid}


@protected.post("/api/oc/abort")
async def oc_abort(request: Request):
    body = await request.json()
    sid = str((body or {}).get("session_id") or "")
    if not oc_client.valid_id(sid):
        raise HTTPException(400, "bad session id")
    try:
        return {"ok": await oc_client.abort(sid)}
    except httpx.HTTPError:
        return JSONResponse({"detail": "desktop offline"}, status_code=503)


@protected.post("/api/oc/chat")
async def oc_chat(request: Request):
    body = await request.json()
    text = str((body or {}).get("text") or "").strip()
    sid = str((body or {}).get("session_id") or "") or None
    if not text:
        raise HTTPException(400, "empty prompt")
    if len(text) > _MAX_PROMPT:
        raise HTTPException(413, "prompt too long")
    if sid and not oc_client.valid_id(sid):
        raise HTTPException(400, "bad session id")
    return StreamingResponse(
        _logged_turn(sid, oc_client.stream_turn(sid, text)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
