"""/oc: drive opencode on Wai's desktop from the phone (owner-only).

Everything here is on `protected`: opencode runs with Wai's desktop shell
behind it, so reaching these routes is reaching that shell. Never move a
route to guest_protected. Pinned by tests/test_oc_routes.py.
Client + topology: oc_client.py. ARCHITECTURE.md §20 (/oc)."""
import json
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


def _read_attached() -> str:
    try:
        sid = json.loads(_ATTACHED.read_text()).get("id") or ""
    except (OSError, ValueError, AttributeError):
        return ""
    return sid if oc_client.valid_id(sid) else ""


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
        oc_client.stream_turn(sid, text),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
