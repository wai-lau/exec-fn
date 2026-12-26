"""TTS page + WebSocket reverse-proxy to the home GPU server.

The TTS models (Kokoro/Chatterbox) run on a home box reached over an SSH
reverse tunnel bound to the Docker bridge gateway on the droplet. This serves
the /tts UI behind the normal session auth and proxies its WebSocket + the
voices list through to that upstream, so the browser only ever talks
same-origin -- cookie auth, which (unlike HTTP basic auth) rides the WS
handshake reliably on mobile."""

import asyncio
import json
import time

import httpx
import websockets
from fastapi import HTTPException, Request, WebSocket
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

from auth import SESSION_TOKEN, is_guest_session
from gpu_mode_client import (ACTIONS, GPU_MODE_TOKEN, GPU_MODE_UPSTREAM, UnsupportedMode, effective_mode, fetch_mode,
                             needs_user_confirm, switch_mode)
from pages import _render_page, _tmpl
from routers import guest_protected, protected, public
from tts_routing import (PIPER_UPSTREAM, TTS_UPSTREAM, died_mid_utterance, merge_voices,
                         pick_upstream, upstream_headers)

# SSE fan-out for GPU-mode changes: every open /hosaka page subscribes so
# a switch on one page reflects live on the others. Only actual switches are
# pushed (the initial state comes from GET /api/hosaka/mode on load).
_mode_subscribers: list[asyncio.Queue] = []

# Mode-stream tick. Doubles as the keepalive and as the poll that catches an
# out-of-band change (home-box-side switch, watchdog restart, a wedged
# hosaka-server under a mode still claiming homo) -- those never reach
# _mode_subscribers, which only carries switches made through this app.
_MODE_POLL_S = 15

# After a homo (or lomo) switch the box still has to load models before /v1/voices
# answers. Without a grace the next poll reads "homo but no TTS" and reports
# idle, so the strip flips to idle and back the moment loading finishes. Assume
# live for this long after a homo switch instead of flapping.
_HOMO_GRACE_S = 90
_homo_until = 0.0


async def _broadcast_mode(mode: str) -> None:
    for q in list(_mode_subscribers):
        await q.put(mode)


# Owner-only since 2026-11-10 (was guest-or-full). /api/hosaka/health and the
# two sockets stay guest-or-full: /tarot's reader narrates through them.
@protected.get("/hosaka", response_class=HTMLResponse)
async def tts_page():
    return _render_page("hosaka", _tmpl("tts.html"), full_height=True)


async def _get_voices(upstream: str):
    async with httpx.AsyncClient(timeout=5, headers=upstream_headers()) as client:
        r = await client.get(f"http://{upstream}/v1/voices")
        return r.json()


@protected.get("/api/hosaka/voices")
async def tts_voices():
    async def safe(upstream: str):
        try:
            return await _get_voices(upstream)
        except Exception:
            return []

    # Concurrent: a slow/down home box must not stall the page-load behind its
    # full timeout (the piper side is local and fast). Mirrors tts_health.
    piper_voices, home_voices = await asyncio.gather(safe(PIPER_UPSTREAM), safe(TTS_UPSTREAM))
    return JSONResponse(merge_voices(piper_voices, home_voices))


async def _live(upstream: str) -> bool:
    """Is this TTS upstream really answering. A bound tunnel port is NOT liveness
    (the listener stays bound on the droplet with the home box off), so only an
    actual /v1/voices response counts."""
    try:
        async with httpx.AsyncClient(timeout=3, headers=upstream_headers()) as client:
            r = await client.get(f"http://{upstream}/v1/voices")
            r.raise_for_status()
            return True
    except Exception:
        return False


@guest_protected.get("/api/hosaka/health")
async def tts_health():
    """ok if EITHER upstream answers. Glados alone (home box down) is still ok;
    the UI greys out GPU voices but keeps glados live."""
    home, piper = await asyncio.gather(_live(TTS_UPSTREAM), _live(PIPER_UPSTREAM))
    ok = home or piper
    return JSONResponse({"ok": ok, "home": home, "piper": piper}, status_code=200 if ok else 503)


async def _current_mode() -> str:
    """The mode to report: what the box claims, corrected against whether its TTS
    is actually answering (see gpu_mode_client.effective_mode). Probed
    concurrently so the strip never waits out both timeouts in series."""
    reported, tts_live = await asyncio.gather(
        fetch_mode(GPU_MODE_UPSTREAM, GPU_MODE_TOKEN), _live(TTS_UPSTREAM))
    return effective_mode(reported, tts_live or time.monotonic() < _homo_until)


@protected.get("/api/hosaka/mode")
async def gpu_mode_get():
    """Current GPU mode (homo/lomo), or 'unavailable' if the home box or its TTS is
    unreachable. Owner-only: guests never see the control."""
    return JSONResponse({"mode": await _current_mode()})


@protected.post("/api/hosaka/mode")
async def gpu_mode_post(request: Request):
    body = await request.json()
    action = body.get("action")
    force = bool(body.get("force"))
    if action not in ACTIONS:
        raise HTTPException(status_code=400, detail="bad action")
    if needs_user_confirm(action, len(_audio_conns), force):
        raise HTTPException(status_code=409, detail={"detail": "active_users", "count": len(_audio_conns)})
    try:
        mode = await switch_mode(GPU_MODE_UPSTREAM, GPU_MODE_TOKEN, action)
    except UnsupportedMode:
        # The box is up and unchanged; it just has no such action yet (lomo
        # before the home box grows /lomo). Say so -- reporting `gone` lit the
        # strip's nomo, which read as the click having switched it off.
        raise HTTPException(status_code=501, detail={"detail": "unsupported", "action": action})
    global _homo_until
    _homo_until = time.monotonic() + _HOMO_GRACE_S if mode in ("homo", "lomo") else 0.0
    mode = effective_mode(mode, tts_live=True)  # models still loading: the grace covers it
    await _broadcast_mode(mode)  # live-sync the other open /hosaka pages
    return JSONResponse({"mode": mode})


@protected.get("/api/hosaka/mode/stream")
async def gpu_mode_stream():
    """SSE of GPU-mode changes so open /hosaka pages stay in sync live.

    Two sources, because a switch through this app is not the only way the mode
    moves. A POST here pushes instantly via `_mode_subscribers`; everything else
    -- a switch made at the home box, a watchdog restart, hosaka-server dying
    under a mode that still claims homo -- is invisible to that queue, and the
    strip used to sit wrong until the tab was reloaded or refocused. So the
    keepalive tick doubles as a poll of the real state and emits on any change.
    Only actual changes are sent; an unchanged poll falls through to a comment,
    so an idle stream still costs one line per tick."""
    q: asyncio.Queue = asyncio.Queue()
    _mode_subscribers.append(q)

    async def gen():
        last = None
        try:
            while True:
                try:
                    mode = await asyncio.wait_for(q.get(), timeout=_MODE_POLL_S)
                except asyncio.TimeoutError:
                    mode = await _current_mode()
                    if mode == last:
                        yield ": keepalive\n\n"
                        continue
                last = mode
                yield f"data: {json.dumps({'mode': mode})}\n\n"
        finally:
            try:
                _mode_subscribers.remove(q)
            except ValueError:
                pass

    return StreamingResponse(gen(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })


async def _pump_to_client(ws, conns, upstream, url, busy):
    try:
        async for msg in upstream:
            if isinstance(msg, (bytes, bytearray)):
                await ws.send_bytes(msg)
            else:
                await ws.send_text(msg)
                try:
                    if json.loads(msg).get("type") in ("end", "error"):
                        busy[url] = False
                except Exception:
                    pass
    finally:
        # The upstream ended the stream. If an utterance was still in flight it
        # died WITHOUT an {end}/{error} (home box crashed, tunnel dropped, GPU
        # server restarted mid-sentence), and the client is waiting on a terminal
        # frame that will never come -- /tarot paces its typewriter off the audio
        # clock, so it spins forever with the text stuck part-revealed. Synthesize
        # the missing frame so every consumer takes its normal error path.
        if died_mid_utterance(conns, busy, url, upstream):
            busy[url] = False
            try:
                await ws.send_text(json.dumps(
                    {"type": "error", "detail": "tts upstream closed mid-utterance"}))
            except Exception:
                pass
        if conns.get(url) is upstream:
            conns.pop(url, None)  # dead connection; the next utterance reconnects


# Live presence: every open /hosaka AND /tarot tab holds a presence socket
# (separate from the audio /ws/hosaka, which only opens on Speak -- Exec voice
# speaks over that one but never opens this). A /tarot reader is a person on the
# voice backend, so they count even though /tarot renders no count of its own.
# The broadcast {count} is the TOTAL including the receiving tab; each client
# subtracts its own socket to show "N other people speaking". This set is the
# source of truth for that display only, NOT for the GPU-mode kill-switch guard
# (see _audio_conns below); we re-broadcast the count on every join/leave.
_presence: set[WebSocket] = set()
# Serializes broadcasts so two concurrent join/leave events can't interleave
# their sends -- without this, a broadcast computed with a smaller/staler
# count could finish AFTER a fresher one, leaving some tabs showing a stale
# number until the next join/leave.
_presence_lock = asyncio.Lock()


async def _broadcast_presence():
    async with _presence_lock:
        n = len(_presence)
        payload = json.dumps({"count": n})
        for c in list(_presence):
            try:
                await c.send_text(payload)
            except Exception:
                _presence.discard(c)


@public.websocket("/ws/hosaka/presence")
async def ws_presence(ws: WebSocket):
    # Same cookie gate as the audio socket (full owner OR guest session).
    if (ws.cookies.get("session") != SESSION_TOKEN
            and not is_guest_session(ws.cookies.get("guest_session"))):
        await ws.close(code=1008)
        return
    await ws.accept()
    _presence.add(ws)
    await _broadcast_presence()
    try:
        while True:
            m = await ws.receive()
            if m["type"] == "websocket.disconnect":
                break
    except Exception:
        pass
    finally:
        _presence.discard(ws)
        await _broadcast_presence()


async def _ws_connect(conns, pumps, ws, url, busy):
    """Lazily open and cache one upstream WS per backend URL."""
    if url not in conns:
        up = await websockets.connect(
            f"ws://{url}/v1/audio/stream", max_size=None, additional_headers=upstream_headers()
        )
        conns[url] = up
        busy[url] = False
        pumps.append(asyncio.create_task(_pump_to_client(ws, conns, up, url, busy)))
    return conns[url]


async def _ws_dispatch(ws, conns, pumps):
    """Forward client messages to the right upstream, routed per utterance."""
    busy: dict[str, bool] = {}  # url -> an utterance is in flight (no {end}/{error} yet)
    while True:
        m = await ws.receive()
        if m["type"] == "websocket.disconnect":
            break
        if m.get("text") is None:
            continue  # the audio protocol is client->server JSON utterances only
        try:
            req = json.loads(m["text"])
        except Exception:
            await ws.send_text(json.dumps({"type": "error", "detail": "bad request json"}))
            continue
        url = pick_upstream(req, TTS_UPSTREAM, PIPER_UPSTREAM)
        if busy.get(url):
            # The client already flushed local playback for a new utterance while
            # the previous one on this same upstream connection is still generating
            # (no {end}/{error} seen) -- sending on the live socket would interleave
            # the old utterance's trailing frames into the new one's stream. Cut the
            # stale connection instead; _ws_connect below opens a fresh one.
            stale = conns.pop(url, None)
            if stale is not None:
                try:
                    await stale.close()
                except Exception:
                    pass
        try:
            up = await _ws_connect(conns, pumps, ws, url, busy)
            busy[url] = True
            await up.send(m["text"])
        except Exception:
            # A dead/stale cached upstream must fail only THIS utterance, not tear
            # down the whole session -- a mid-session home-box death would
            # otherwise also drop a live glados connection. Evict so the next
            # utterance reconnects; the stale pump ends when its upstream closes.
            conns.pop(url, None)
            busy[url] = False
            await ws.send_text(json.dumps({"type": "error", "detail": "tts upstream unreachable"}))
            continue


# Active audio listeners: every open /ws/hosaka socket (Speak in progress or just
# holding the connection) -- who may hear a GPU-mode switch, which the strip asks
# about first (needs_user_confirm). Distinct from _presence above, which is
# /hosaka-PAGE-only and misses /tarot + Exec voice, both of which stream audio
# here without ever opening a /hosaka tab. No broadcast reads this set, so no
# lock is needed -- add/discard are the only operations.
_audio_conns: set[WebSocket] = set()


@public.websocket("/ws/hosaka")
async def ws_tts(ws: WebSocket):
    if (ws.cookies.get("session") != SESSION_TOKEN
            and not is_guest_session(ws.cookies.get("guest_session"))):
        await ws.close(code=1008)
        return
    await ws.accept()
    _audio_conns.add(ws)
    conns: dict[str, object] = {}  # upstream url -> open websocket
    pumps: list = []  # upstream->client pump tasks
    try:
        await _ws_dispatch(ws, conns, pumps)
    except Exception:
        pass
    finally:
        _audio_conns.discard(ws)
        for t in pumps:
            t.cancel()
        # Snapshot: a cancelled pump's finally pops its own entry out of `conns`,
        # and it gets to run during the awaits below -- iterating the live dict
        # would raise "changed size during iteration".
        for up in list(conns.values()):
            try:
                await up.close()
            except Exception:
                pass
        try:
            await ws.close()
        except Exception:
            pass
