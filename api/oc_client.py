"""Client for opencode running on Wai's desktop (the /oc page).

Topology (same idiom as hosaka): `opencode serve` listens on the desktop's
loopback; an SSH reverse tunnel from the desktop binds it on the droplet's
docker bridge, so the container reaches it at OC_URL (172.17.0.1:8133).
Desktop units + install: oc-box/README.md. ARCHITECTURE.md §20 (/oc).

Speaks opencode's classic server API: /session, /session/{id}/message,
/session/{id}/abort, /event. A turn POSTs the prompt (synchronous: it returns
the finished assistant message) while reading /event for live text and tool
lines. If /event is missing or drops, the POST's reply alone still lands, so
the page degrades to "whole answer at the end", never to nothing.

Frames sent to the page (SSE, mtg's vocabulary plus three):
  {type:'session', id}   the session this turn ran in (new or continued)
  {type:'text', delta}   assistant text as it streams
  {type:'tool', name, summary}   one line per finished tool call
  {type:'done', text}    the final assistant text (authoritative)
  {type:'error', detail}
"""
import asyncio
import base64
import json
import os
from pathlib import Path
import re

import httpx

_OC_URL = os.environ.get("OC_URL", "http://172.17.0.1:8133").rstrip("/")
# opencode's own server password (OPENCODE_SERVER_PASSWORD on the desktop);
# Basic auth, user "opencode". Unset on both ends = no header sent.
# The password file (gitignored data dir) is read per request, so dropping it in
# takes effect at once: an env var only lands when the container is recreated.
_OC_PASSWORD_FILE = Path(__file__).resolve().parent / "data" / "oc_password"


def _password() -> str:
    env = os.environ.get("OC_PASSWORD", "")
    if env:
        return env
    try:
        return _OC_PASSWORD_FILE.read_text().strip()
    except OSError:
        return ""
_CONNECT_TIMEOUT = 3.0
_KEEPALIVE_S = 15.0  # nginx drops a silent proxied response at 60s

# opencode ids look like ses_xxx; anything else never reaches a URL path.
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def valid_id(value: str) -> bool:
    return bool(value) and bool(_ID_RE.match(value))


def _headers() -> dict:
    pw = _password()
    if not pw:
        return {}
    tok = base64.b64encode(f"opencode:{pw}".encode()).decode()
    return {"Authorization": f"Basic {tok}"}


def _frame(event: dict) -> bytes:
    return f"data: {json.dumps(event)}\n\n".encode()


def _client(read: float | None = 10.0) -> httpx.AsyncClient:
    timeout = httpx.Timeout(read, connect=_CONNECT_TIMEOUT)
    return httpx.AsyncClient(base_url=_OC_URL, timeout=timeout, headers=_headers())


async def health() -> dict:
    """{ok, sessions} if opencode answers, else {ok: False, detail}."""
    try:
        async with _client(4.0) as c:
            r = await c.get("/session")
        if r.status_code != 200:
            return {"ok": False, "detail": f"opencode {r.status_code}"}
        return {"ok": True}
    except httpx.HTTPError:
        return {"ok": False, "detail": "desktop offline"}


async def sessions() -> list:
    async with _client() as c:
        r = await c.get("/session")
        r.raise_for_status()
        rows = r.json()
    out = [{"id": s.get("id"), "title": s.get("title") or "",
            "updated": (s.get("time") or {}).get("updated")}
           for s in rows if isinstance(s, dict) and valid_id(s.get("id") or "")]
    out.sort(key=lambda s: s["updated"] or 0, reverse=True)
    return out


def tool_summary(part: dict) -> str:
    """One short line for a tool part: its most telling input field."""
    state = part.get("state") or {}
    inp = state.get("input") or {}
    for key in ("command", "filePath", "file_path", "pattern", "path", "url", "query",
                "description"):
        val = inp.get(key)
        if isinstance(val, str) and val:
            return val[:200]
    return (state.get("title") or "")[:200]


def text_of(parts: list) -> str:
    """The visible answer: the text parts, joined (reasoning and synthetic dropped)."""
    return "".join(p.get("text") or "" for p in parts or []
                   if p.get("type") == "text" and not p.get("synthetic"))


_COMPACTING = {"type": "note", "text": "compacting the session (it got long)"}


def _role(info: dict) -> str:
    """A message's role, with opencode's compaction summary (an assistant
    message written when the context fills) as its own role: it is
    bookkeeping, never a reply to show (2026-12-12: one ran 4+ minutes)."""
    # summary is True only on the compaction reply; user turns carry a
    # summary OBJECT ({"diffs": [...]}) and are ordinary prompts.
    if info.get("summary") is True or info.get("mode") == "compaction":
        return "compaction"
    return info.get("role") or ""


def compacting(messages: list) -> bool:
    """Whether the session's newest message is an unfinished compaction."""
    info = ((messages or [{}])[-1].get("info")) or {}
    return _role(info) == "compaction" and not (info.get("time") or {}).get("completed")


def to_history(messages: list) -> list:
    """opencode's [{info, parts}] as [{role, text, tools:[{name, summary}]}]."""
    out = []
    for m in messages or []:
        info, parts = m.get("info") or {}, m.get("parts") or []
        role = _role(info)
        if role not in ("user", "assistant"):
            continue
        if all(p.get("type") == "compaction" for p in parts):
            continue  # the empty user turn that asks for a compaction
        tools = [{"name": p.get("tool") or "", "summary": tool_summary(p)}
                 for p in parts if p.get("type") == "tool"]
        out.append({"role": role, "text": text_of(parts), "tools": tools})
    return out


async def history(session_id: str) -> list:
    async with _client(15.0) as c:
        r = await c.get(f"/session/{session_id}/message")
        r.raise_for_status()
        return to_history(r.json())


async def busy(session_id: str) -> bool:
    """Whether opencode is still working a turn in this session. Idle
    sessions are absent from /session/status; busy ones read {"type": "busy"}."""
    async with _client() as c:
        r = await c.get("/session/status")
        r.raise_for_status()
        state = (r.json() or {}).get(session_id) or {}
    return bool(state) and state.get("type") != "idle"


async def abort(session_id: str) -> bool:
    async with _client() as c:
        r = await c.post(f"/session/{session_id}/abort")
    return r.status_code < 300


class _EventFilter:
    """Turns opencode /event payloads for ONE session into page frames.

    Text streams as message.part.delta events (opencode 1.19: partID, field,
    delta; no part type, and reasoning deltas also say field "text"), with
    message.part.updated carrying the part's type first and its whole text at
    the end; older servers send only the repeated updates. Either way this
    emits only text not yet sent. A part's message
    role comes from message.updated, which can arrive after the part: parts of a
    message whose role is not yet known wait, so the user's own prompt (also a
    text part) is never echoed back as the reply."""

    def __init__(self, session_id: str):
        self.sid = session_id
        self.roles: dict[str, str] = {}
        self.pending: dict[str, list] = {}
        self.sent: dict[str, int] = {}
        self.tools_done: set[str] = set()
        self.part_types: dict[str, str] = {}
        self.rejoined: set[str] = set()
        self.noted = False  # the compaction note goes out once
        self.streamed = False

    def seed(self, messages: list) -> None:
        """Mark what the session already holds as known and sent, so a page
        that rejoins a running turn gets only what comes next (history shows
        the rest). opencode keeps a part's text empty until the part ends, so
        text streamed before the rejoin is lost to the live view."""
        for m in messages or []:
            info = m.get("info") or {}
            self.roles[info.get("id") or ""] = _role(info)
            for part in m.get("parts") or []:
                pid = part.get("id") or ""
                self.part_types[pid] = part.get("type") or ""
                self.sent[pid] = len(part.get("text") or "")
                if part.get("type") == "text" and not (part.get("time") or {}).get("end"):
                    self.rejoined.add(pid)  # its deltas count from here, not from 0
                if (part.get("state") or {}).get("status") in ("completed", "error"):
                    self.tools_done.add(pid)

    def feed(self, ev: dict) -> list[dict]:
        kind, props = ev.get("type"), ev.get("properties") or {}
        if kind == "message.updated":
            info = props.get("info") or {}
            if info.get("sessionID") != self.sid or not info.get("id"):
                return []
            self.roles[info["id"]] = _role(info)
            out = []
            for part in self.pending.pop(info["id"], []):
                out += self._part(part)
            return out
        if kind == "message.part.updated":
            part = props.get("part") or {}
            if part.get("sessionID") != self.sid:
                return []
            if part.get("type") == "compaction" and not self.noted:
                self.noted = True
                return [dict(_COMPACTING)]
            self.part_types[part.get("id") or ""] = part.get("type") or ""
            mid = part.get("messageID") or ""
            if mid not in self.roles:
                self.pending.setdefault(mid, []).append(part)
                return []
            return self._part(part)
        if kind == "message.part.delta":
            return self._delta(props)
        return []

    def _delta(self, props: dict) -> list[dict]:
        """A text delta for a part already known to be assistant text; any
        other delta waits for that part's full message.part.updated."""
        pid, delta = props.get("partID") or "", props.get("delta")
        if (props.get("sessionID") != self.sid or props.get("field") != "text"
                or not isinstance(delta, str) or not delta
                or self.part_types.get(pid) != "text"
                or self.roles.get(props.get("messageID")) != "assistant"):
            return []
        self.sent[pid] = self.sent.get(pid, 0) + len(delta)
        self.streamed = True
        return [{"type": "text", "delta": delta}]

    def _part(self, part: dict) -> list[dict]:
        if self.roles.get(part.get("messageID")) != "assistant":
            return []
        pid = part.get("id") or ""
        if part.get("type") == "text" and not part.get("synthetic"):
            if pid in self.rejoined:
                return []  # its full text would repeat what the deltas sent
            text = part.get("text") or ""
            seen = self.sent.get(pid, 0)
            if len(text) <= seen:
                return []
            self.sent[pid] = len(text)
            self.streamed = True
            return [{"type": "text", "delta": text[seen:]}]
        if part.get("type") == "tool":
            status = (part.get("state") or {}).get("status")
            if status in ("completed", "error") and pid not in self.tools_done:
                self.tools_done.add(pid)
                name = part.get("tool") or "tool"
                if status == "error":
                    name += " (failed)"
                return [{"type": "tool", "name": name, "summary": tool_summary(part)}]
        return []


async def _pump_events(client: httpx.AsyncClient, filt: _EventFilter, q: asyncio.Queue,
                       ready: asyncio.Event):
    """Relay /event frames for this session into q until cancelled."""
    try:
        async with client.stream("GET", "/event") as r:
            ready.set()
            if r.status_code != 200:
                return
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                try:
                    ev = json.loads(line[5:].strip())
                except ValueError:
                    continue
                for frame in filt.feed(ev):
                    await q.put(frame)
    except httpx.HTTPError:
        pass  # live view lost; the POST's reply still lands
    finally:
        ready.set()


async def _new_session(client: httpx.AsyncClient) -> str:
    r = await client.post("/session", json={})
    r.raise_for_status()
    sid = (r.json() or {}).get("id") or ""
    if not valid_id(sid):
        raise ValueError("opencode returned no session id")
    return sid


async def _relay_until(post: asyncio.Task, q: asyncio.Queue):
    """Yield queued event frames (and keepalives) until the POST finishes."""
    while not post.done():
        getter = asyncio.create_task(q.get())
        done, _ = await asyncio.wait({getter, post}, timeout=_KEEPALIVE_S,
                                     return_when=asyncio.FIRST_COMPLETED)
        if getter in done:
            yield _frame(getter.result())
        else:
            getter.cancel()
            if not done:
                yield b": keepalive\n\n"
    await asyncio.sleep(0.2)  # let the last part events land
    while not q.empty():
        yield _frame(q.get_nowait())


def _final_frames(r: httpx.Response, streamed: bool) -> list[bytes]:
    """The POST's finished reply as frames: tools (if /event showed none),
    the model's error if any, then the authoritative final text."""
    if r.status_code >= 300:
        return [_frame({"type": "error", "detail": f"opencode {r.status_code}"})]
    body = r.json() if r.content else {}
    parts = body.get("parts") or []
    out = [] if streamed else [
        _frame({"type": "tool", "name": p.get("tool") or "tool", "summary": tool_summary(p)})
        for p in parts if p.get("type") == "tool"]
    err = (body.get("info") or {}).get("error")
    if err:
        detail = (err.get("data") or {}).get("message") or err.get("name") or "error"
        out.append(_frame({"type": "error", "detail": str(detail)[:500]}))
    out.append(_frame({"type": "done", "text": text_of(parts)}))
    return out


async def _until_idle(client: httpx.AsyncClient, session_id: str) -> None:
    """Return once opencode reports this session idle (polled every 2s)."""
    while True:
        r = await client.get("/session/status")
        r.raise_for_status()
        if not ((r.json() or {}).get(session_id) or {}):
            return
        await asyncio.sleep(2)


async def follow_turn(session_id: str):
    """Yield SSE frames for a turn already running (the page lost its own
    stream, or reloaded): new text and tool lines until the session idles."""
    timeout = httpx.Timeout(None, connect=_CONNECT_TIMEOUT)
    try:
        async with httpx.AsyncClient(base_url=_OC_URL, timeout=timeout,
                                     headers=_headers()) as client:
            filt, q, ready = _EventFilter(session_id), asyncio.Queue(), asyncio.Event()
            events = asyncio.create_task(_pump_events(client, filt, q, ready))
            watch = None
            try:
                await asyncio.wait_for(ready.wait(), 5)
                r = await client.get(f"/session/{session_id}/message")
                r.raise_for_status()
                filt.seed(r.json())
                if compacting(r.json()):
                    filt.noted = True
                    yield _frame(dict(_COMPACTING))
                watch = asyncio.create_task(_until_idle(client, session_id))
                async for frame in _relay_until(watch, q):
                    yield frame
            finally:
                events.cancel()
                if watch:
                    watch.cancel()
        yield _frame({"type": "done", "text": ""})
    except httpx.ConnectError:
        yield _frame({"type": "error", "detail": "desktop offline (opencode unreachable)"})
    except (httpx.HTTPError, ValueError, asyncio.TimeoutError) as e:
        yield _frame({"type": "error", "detail": f"opencode: {type(e).__name__}"})


async def stream_turn(session_id: str | None, text: str):
    """Yield SSE frames for one prompt. Failures become an error frame."""
    timeout = httpx.Timeout(None, connect=_CONNECT_TIMEOUT)
    try:
        async with httpx.AsyncClient(base_url=_OC_URL, timeout=timeout,
                                     headers=_headers()) as client:
            sid = session_id or await _new_session(client)
            yield _frame({"type": "session", "id": sid})
            filt, q, ready = _EventFilter(sid), asyncio.Queue(), asyncio.Event()
            events = asyncio.create_task(_pump_events(client, filt, q, ready))
            try:
                await asyncio.wait_for(ready.wait(), 5)
            except asyncio.TimeoutError:
                pass  # no live view; the POST's reply still lands
            post = asyncio.create_task(client.post(
                f"/session/{sid}/message",
                json={"parts": [{"type": "text", "text": text}]}))
            try:
                async for frame in _relay_until(post, q):
                    yield frame
            finally:
                events.cancel()
            for frame in _final_frames(post.result(), filt.streamed):
                yield frame
    except httpx.ConnectError:
        yield _frame({"type": "error", "detail": "desktop offline (opencode unreachable)"})
    except (httpx.HTTPError, ValueError) as e:
        yield _frame({"type": "error", "detail": f"opencode: {type(e).__name__}"})
