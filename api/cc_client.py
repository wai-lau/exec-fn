"""Client for the sandboxed Claude Code sidecar (see /exec-fn/claude-box/).

Claude Code cannot run in this container -- python:3.12-slim carries no node, no
`claude` binary and no credentials -- so it runs on the droplet HOST as its own
unprivileged user (cc-agent, cwd /srv/cc-sandbox) and we reach it over the
docker bridge, the same shape as the hosaka/emet/printer upstreams minus the SSH
tunnel. The bridge port is host-only, but every container on the box can reach
it, so each call carries a shared secret.

Everything here degrades instead of raising: the sidecar can be down (unit
stopped), busy (MAX_CONCURRENT is 1 -- a memory ceiling, not politeness), or
logged out (cc-agent's subscription OAuth expired). None of those are 500s --
the page renders the state and stays usable."""

import asyncio
import json
import os
import time

import httpx

# Docker bridge gateway -> the host-side sidecar, matching emet/hosaka.
_CC_URL = os.environ.get("CC_SIDECAR_URL", "http://172.17.0.1:8129")
_TOKEN = os.environ.get("CC_SIDECAR_TOKEN", "")
# Health is a liveness probe and must fail fast; a query is an agent run and may
# legitimately think for minutes, so it gets no total cap here -- the sidecar's
# own idle timeout is the clamp. nginx is a second one: `location /` sets no
# proxy_read_timeout, so its 60s default cuts a response that goes silent.
# _KEEPALIVE_S is what keeps a quiet stream under it.
_HEALTH_TIMEOUT = float(os.environ.get("CC_HEALTH_TIMEOUT", "3"))
_CONNECT_TIMEOUT = float(os.environ.get("CC_CONNECT_TIMEOUT", "3"))
# How long a send waits for the sidecar's single run slot before giving up
# busy, and how often it asks. A normal turn is seconds to a couple of minutes.
_BUSY_WAIT_S = float(os.environ.get("CC_BUSY_WAIT", "300"))
_BUSY_POLL_S = 0.5
_KEEPALIVE_S = 15.0
# A limited turn (claude-box/limited.mjs) has its own sidecar paths: a sidecar without them
# answers 404, where a flag it does not know would run the turn with every tool.
_LIMITED = "-limited"


def _headers() -> dict:
    return {"x-cc-token": _TOKEN, "content-type": "application/json"}


async def health() -> dict:
    """{ok, busy, active} -- or {ok: False, unreachable: True} when the unit is
    down. A bound port is not liveness (same rule as /api/hosaka/health), so this
    wants a real response body, not a successful connect."""
    if not _TOKEN:
        return {"ok": False, "unreachable": True, "detail": "CC_SIDECAR_TOKEN unset"}
    try:
        async with httpx.AsyncClient(timeout=_HEALTH_TIMEOUT) as client:
            r = await client.get(f"{_CC_URL}/health", headers=_headers())
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        return {"ok": False, "unreachable": True, "detail": str(exc)}


async def sessions() -> dict:
    """Past conversations for the /list picker: `{current, sessions:[...]}`.

    Scoped sidecar-side to this sandbox's cwd, so the account's other sessions
    never appear. Unreachable degrades to an empty list, never an error.
    """
    if not _TOKEN:
        return {"sessions": []}
    try:
        async with httpx.AsyncClient(timeout=_HEALTH_TIMEOUT * 3) as client:
            r = await client.get(f"{_CC_URL}/sessions", headers=_headers())
            r.raise_for_status()
            return r.json()
    except Exception:
        return {"sessions": []}


async def resume(session_id: str) -> dict:
    """Point the thread at an existing conversation. The pointer IS the thread,
    so nothing is copied and nothing is lost; the sidecar refuses an id that is
    not one of this sandbox's own."""
    if not _TOKEN:
        return {"ok": False}
    try:
        async with httpx.AsyncClient(timeout=_HEALTH_TIMEOUT * 3) as client:
            r = await client.post(
                f"{_CC_URL}/resume", headers=_headers(), json={"sessionId": session_id}
            )
            return r.json()
    except Exception:
        return {"ok": False}


async def title() -> dict:
    """The conversation's generated title: `{sessionId, title}`.

    The SDK writes a summary per session (and honours a rename), which is what
    the CLI's own status line shows -- a real name rather than the first words
    typed. Absent on a brand-new conversation, so the page falls back to the
    transcript's opening line. Never raises: a bar without a title is fine, a
    500 on the page is not.
    """
    if not _TOKEN:
        return {"title": None}
    try:
        async with httpx.AsyncClient(timeout=_HEALTH_TIMEOUT * 3) as client:
            r = await client.get(f"{_CC_URL}/title", headers=_headers())
            r.raise_for_status()
            return r.json()
    except Exception:
        return {"title": None}


async def generate_title(messages: list) -> dict:
    """A written-and-checked rolling title: `{title, attempts, ok}`.

    Runs on the SUBSCRIPTION, not the API key -- same account /cc itself uses,
    so naming a conversation costs no per-token credit. The sidecar writes a
    title, then makes a SECOND independent call to judge whether it is title
    shaped and retries once with that feedback (title-gen.mjs).

    Generous timeout: that is up to four CLI subprocesses at ~7s each, and it
    runs in the background off `cc:reply-done`, so nothing is waiting on it.
    Never raises -- `cc_title.rolling_title` keeps the last good title.
    """
    if not _TOKEN:
        return {"title": None}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=_CONNECT_TIMEOUT)) as client:
            r = await client.post(
                f"{_CC_URL}/title-gen", headers=_headers(), json={"messages": messages},
            )
            r.raise_for_status()
            return r.json()
    except Exception:
        return {"title": None}


async def limits() -> dict:
    """The subscription's 5h / 7d windows, for the status bar.

    The SDK does not carry these (`rate_limit_event` is declared but never
    emitted by the shipped runtime), so the sidecar asks the same
    `/api/oauth/usage` endpoint the CLI uses and hands back percentages only --
    cc-agent's OAuth token never leaves that process. Unreachable or
    not-logged-in degrades to {ok: False}: the bar omits the fields rather than
    showing a number it cannot stand behind.
    """
    if not _TOKEN:
        return {"ok": False}
    try:
        async with httpx.AsyncClient(timeout=_HEALTH_TIMEOUT * 3) as client:
            r = await client.get(f"{_CC_URL}/limits", headers=_headers())
            r.raise_for_status()
            return r.json()
    except Exception:
        return {"ok": False}


async def history() -> dict:
    """The ongoing conversation, replayed on page load.

    The sidecar owns the thread (a pointer file), not the browser — so this
    returns the same conversation on a phone and a laptop, and survives a
    reload. Unreachable degrades to an empty thread, never an error: the page
    must still open and accept a message."""
    if not _TOKEN:
        return {"sessionId": None, "messages": [], "unreachable": True}
    try:
        async with httpx.AsyncClient(timeout=_HEALTH_TIMEOUT * 3) as client:
            r = await client.get(f"{_CC_URL}/history", headers=_headers())
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        return {"sessionId": None, "messages": [], "unreachable": True, "detail": str(exc)}


async def interrupt() -> dict:
    """Stop the run in flight. Hanging up no longer does (the sidecar lets a
    run outlive its caller), so the panel's interrupt asks for it by name.
    Never raises: a sidecar that cannot be reached has nothing to stop."""
    if not _TOKEN:
        return {"ok": False, "detail": "CC_SIDECAR_TOKEN unset"}
    try:
        async with httpx.AsyncClient(timeout=_HEALTH_TIMEOUT) as client:
            r = await client.post(f"{_CC_URL}/interrupt", headers=_headers())
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        return {"ok": False, "detail": str(exc)}


async def new_conversation() -> dict:
    """End the current thread. Drops the pointer only — the old transcript stays
    on disk, so this is never destructive."""
    if not _TOKEN:
        return {"ok": False, "detail": "CC_SIDECAR_TOKEN unset"}
    try:
        async with httpx.AsyncClient(timeout=_HEALTH_TIMEOUT) as client:
            r = await client.post(f"{_CC_URL}/new", headers=_headers())
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        return {"ok": False, "detail": str(exc)}


async def warm(limited: bool = False) -> dict:
    """Have the sidecar start the next turn's process now (claude-box/warm.mjs)."""
    if not _TOKEN:
        return {"ok": False, "detail": "CC_SIDECAR_TOKEN unset"}
    url = f"{_CC_URL}/warm{_LIMITED if limited else ''}"
    try:
        async with httpx.AsyncClient(timeout=_HEALTH_TIMEOUT) as client:
            r = await client.post(url, headers=_headers())
            r.raise_for_status()
            return r.json()
    except Exception as exc:
        return {"ok": False, "detail": str(exc)}


async def stream_query(prompt: str, images: list | None = None, files: list | None = None,
                       limited: bool = False):
    """Yield already-encoded SSE frames from the sidecar, passed straight through.

    The sidecar's event vocabulary (session/text_delta/text/thinking/tool/
    tool_result/done/error) is exactly what the browser renders, so relaying the frames verbatim
    keeps one schema instead of three. Failures are injected as an `error` frame
    rather than raised: the response has already begun streaming by then, so an
    exception would truncate the body with no explanation on the page.

    Any silence longer than _KEEPALIVE_S (a long tool call, a wait for the run
    slot) gets an SSE comment, which the page's parser skips. One task owns the
    upstream read and only the queue read times out: a timeout on the upstream
    itself would cancel the run's stream."""
    q: asyncio.Queue = asyncio.Queue()
    pump = asyncio.create_task(_pump(_query_frames(prompt, images, files, limited), q))
    try:
        while True:
            try:
                frame = await asyncio.wait_for(q.get(), _KEEPALIVE_S)
            except asyncio.TimeoutError:
                yield b": keepalive\n\n"
                continue
            if frame is None:
                return
            yield frame
    finally:
        pump.cancel()   # the caller hung up: close the upstream too


async def _pump(frames, q: asyncio.Queue):
    """Move every frame into q, then None for the end."""
    try:
        async for frame in frames:
            q.put_nowait(frame)
    finally:
        q.put_nowait(None)


def _query_body(prompt: str, images: list | None, files: list | None) -> dict:
    # No session id is sent: the sidecar owns which conversation this is, so
    # every device continues the same thread rather than starting its own.
    body = {"prompt": prompt}
    if images:
        body["images"] = images
    if files:
        # Only the two keys the sidecar reads; it writes them into the sandbox.
        body["files"] = [{"name": str((f or {}).get("name") or "")[:200],
                          "data": (f or {}).get("data") or ""} for f in files]
    return body


async def _query_frames(prompt: str, images: list | None, files: list | None,
                        limited: bool = False):
    """The turn's frames: wait for the run slot, then relay the sidecar."""
    if not _TOKEN:
        yield _frame({"type": "error", "detail": "CC_SIDECAR_TOKEN unset"})
        return

    body = _query_body(prompt, images, files)
    url = f"{_CC_URL}/query{_LIMITED if limited else ''}"
    # connect fails fast; read is unbounded because an agent turn legitimately
    # runs long and the sidecar already enforces its own idle timeout.
    timeout = httpx.Timeout(None, connect=_CONNECT_TIMEOUT)
    # The sidecar runs ONE turn at a time (memory). A second send WAITS for the
    # slot, up to _BUSY_WAIT_S; the page keeps its cursor up and sees one
    # `waiting` frame. Only a slot held past that (a runaway run) still answers
    # busy. The wait polls /health, not /query: the body can carry 20MB of
    # attachments, so it is sent again only once the slot looks free (another
    # send can still take it first, hence the loop).
    deadline = time.monotonic() + _BUSY_WAIT_S
    waited = False
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            while True:
                async with client.stream(
                    "POST", url, headers=_headers(), json=body
                ) as r:
                    if r.status_code != 429:
                        async for frame in _relay(r):
                            yield frame
                        return
                    await r.aread()
                if time.monotonic() >= deadline:
                    yield _frame({"type": "busy", "detail": "a run is already in flight"})
                    return
                if not waited:
                    waited = True
                    yield _frame({"type": "waiting"})
                await asyncio.sleep(_BUSY_POLL_S)
                while time.monotonic() < deadline and await _slot_busy(client):
                    await asyncio.sleep(_BUSY_POLL_S)
    except Exception as exc:
        yield _frame({"type": "error", "detail": f"sidecar unreachable: {exc}"})


async def _slot_busy(client: httpx.AsyncClient) -> bool:
    """Whether a run holds the slot. False when the sidecar cannot say: the
    caller then re-sends, and that answer names what is wrong."""
    try:
        r = await client.get(f"{_CC_URL}/health", headers=_headers(), timeout=_HEALTH_TIMEOUT)
        return bool(r.json().get("busy"))
    except Exception:
        return False


async def _relay(r):
    """A sidecar response that is not a 429, as SSE frames."""
    if r.status_code != 200:
        await r.aread()
        yield _frame({"type": "error", "detail": f"sidecar {r.status_code}"})
        return
    async for line in r.aiter_lines():
        if line.startswith("data: "):
            yield (line + "\n\n").encode()


def _frame(event: dict) -> bytes:
    return f"data: {json.dumps(event)}\n\n".encode()
