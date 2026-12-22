"""/api/cc/query never goes silent long enough for nginx to cut it (60s).

`cc_client.stream_query` sends an SSE comment through any silence: a quiet turn,
or a send queued behind another run. While queued it asks the sidecar's /health
and sends the body (attachments included) again only once the slot is free. The
sidecar here is a fake transport; no test touches the live app.
"""
import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
import cc_client  # noqa: E402

KEEPALIVE = b": keepalive\n\n"


def _data(event):
    return f"data: {json.dumps(event)}\n\n".encode()


class Turn(httpx.AsyncByteStream):
    """A run that says one thing, stays quiet, then finishes."""

    def __init__(self, quiet):
        self.quiet, self.closed, self.finished = quiet, False, False

    async def __aiter__(self):
        yield _data({"type": "text", "text": "hi"})
        await asyncio.sleep(self.quiet)
        self.finished = True
        yield _data({"type": "done"})

    async def aclose(self):
        self.closed = True


class Sidecar:
    """One run slot: `busy_for` health checks pass before it frees."""

    def __init__(self, busy_for=0, quiet=0.0):
        self.busy_for, self.turn = busy_for, Turn(quiet)
        self.posts, self.health = 0, 0

    async def __call__(self, request):
        assert request.headers["x-cc-token"] == "tok"
        if (request.method, request.url.path) == ("GET", "/health"):
            self.health += 1
            self.busy_for -= 1
            return httpx.Response(200, json={"ok": True, "busy": self.busy_for > 0})
        assert (request.method, request.url.path) == ("POST", "/query")
        self.posts += 1
        if self.busy_for > 0:
            return httpx.Response(429, json={"error": "busy"})
        return httpx.Response(200, stream=self.turn)


@pytest.fixture
def sidecar(monkeypatch):
    def install(**kw):
        fake, real = Sidecar(**kw), httpx.AsyncClient
        monkeypatch.setattr(cc_client.httpx, "AsyncClient", lambda **k: real(
            transport=httpx.MockTransport(fake), **k))
        return fake
    monkeypatch.setattr(cc_client, "_TOKEN", "tok")
    monkeypatch.setattr(cc_client, "_KEEPALIVE_S", 0.05, raising=False)
    monkeypatch.setattr(cc_client, "_BUSY_POLL_S", 0.02)
    return install


def _run(limit=5):
    async def go():
        return [f async for f in cc_client.stream_query("hello")]
    return asyncio.run(asyncio.wait_for(go(), limit))


def test_a_quiet_turn_sends_keepalives_and_loses_nothing(sidecar):
    fake = sidecar(quiet=0.3)
    frames = _run()
    assert frames[0] == _data({"type": "text", "text": "hi"})
    assert frames[-1] == _data({"type": "done"})
    assert len(frames) > 3 and set(frames[1:-1]) == {KEEPALIVE}
    assert fake.turn.finished and fake.posts == 1


def test_a_queued_send_keeps_alive_and_posts_the_body_only_twice(sidecar):
    fake = sidecar(busy_for=12)
    frames = _run()
    assert frames[0] == _data({"type": "waiting"})
    assert KEEPALIVE in frames
    assert [f for f in frames if f != KEEPALIVE][1:] == [
        _data({"type": "text", "text": "hi"}), _data({"type": "done"})]
    assert fake.posts == 2 and fake.health == 12


def test_a_slot_that_never_frees_answers_busy(sidecar, monkeypatch):
    monkeypatch.setattr(cc_client, "_BUSY_WAIT_S", 0.2)
    sidecar(busy_for=10_000)
    assert json.loads(_run()[-1][6:])["type"] == "busy"


def test_a_caller_that_hangs_up_closes_the_upstream(sidecar):
    fake = sidecar(quiet=30)

    async def go():
        gen = cc_client.stream_query("hello")
        await anext(gen)
        assert await anext(gen) == KEEPALIVE
        await gen.aclose()
        await asyncio.sleep(0.05)
    asyncio.run(asyncio.wait_for(go(), 5))
    assert fake.turn.closed and not fake.turn.finished
