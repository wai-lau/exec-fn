"""The voice relay (api/routes_tts.py): /hosaka, /tarot and Exec all speak through it.

The two voice backends are stand-ins, so no sound is made and nothing leaves the machine."""
import asyncio
import json
import os
import signal
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _name in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_name, "test")
import routes_tts  # noqa: E402

HOME, PIPER = "home:1", "piper:1"
OWNER = {"cookie": f"session={routes_tts.SESSION_TOKEN}"}
END = json.dumps({"type": "end"})
CUT = "the backend goes away"


class Backend:
    """One connection to a voice backend; it answers each utterance with `script(utterance)`."""

    def __init__(self, url, script):
        self.url, self.script, self.closed = url, script, False
        self.frames = asyncio.Queue()

    async def send(self, text):
        for frame in self.script(json.loads(text)):
            self.frames.put_nowait(frame)

    async def close(self):
        self.closed = True
        self.frames.put_nowait(CUT)

    async def __aiter__(self):
        while (frame := await self.frames.get()) != CUT:
            yield frame


@pytest.fixture(autouse=True)
def no_endless_wait():
    """A frame that never comes fails its test; without this the whole suite would hang."""
    def late(*_):
        raise TimeoutError("the relay sent nothing for 10 s")
    before = signal.signal(signal.SIGALRM, late)
    signal.alarm(10)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, before)


@pytest.fixture
def relay(monkeypatch):
    """`relay.script` answers utterances, `relay.down` names backends that refuse to connect."""
    async def connect(address, **kw):
        url = address.removeprefix("ws://").removesuffix("/v1/audio/stream")
        if url in client.down:
            raise OSError("refused")
        client.opened.append(Backend(url, lambda said: client.script(said)))
        client.headers_sent.append(kw["additional_headers"])
        return client.opened[-1]
    monkeypatch.setattr(routes_tts.websockets, "connect", connect)
    monkeypatch.setattr(routes_tts, "TTS_UPSTREAM", HOME)
    monkeypatch.setattr(routes_tts, "PIPER_UPSTREAM", PIPER)
    monkeypatch.setattr(routes_tts, "_presence", set())
    monkeypatch.setattr(routes_tts, "_presence_lock", asyncio.Lock())
    monkeypatch.setattr(routes_tts, "_homo_until", 0.0)
    app = FastAPI()
    app.include_router(routes_tts.public)
    app.include_router(routes_tts.protected)
    client = TestClient(app)
    client.opened, client.headers_sent, client.down = [], [], set()
    client.script = lambda said: [said["text"].encode(), END]
    with client:        # one event loop for all sockets, as live: across two, a wake-up can be lost
        yield client


def _say(ws, text, voice="nicole"):
    ws.send_text(json.dumps({"text": text, "voice": voice}))


@pytest.mark.parametrize("path", ["/ws/hosaka", "/ws/hosaka/presence"])
def test_a_stranger_is_turned_away(relay, path):
    with pytest.raises(WebSocketDisconnect) as gone:
        with relay.websocket_connect(path, headers={"cookie": "session=wrong"}):
            pass
    assert gone.value.code == 1008 and relay.opened == []


def test_each_voice_goes_to_its_own_backend_and_the_sound_comes_back(relay, monkeypatch):
    monkeypatch.setenv("GPU_MODE_TOKEN", "made-up")
    with relay.websocket_connect("/ws/hosaka", headers=OWNER) as ws:
        for text, voice in (("one", "nicole"), ("two", "glados"), ("three", "charlie_fast")):
            _say(ws, text, voice)
            assert ws.receive_bytes() == text.encode()
            assert ws.receive_text() == END
    assert [b.url for b in relay.opened] == [HOME, PIPER]     # the third reused the first
    assert relay.headers_sent == [{"Authorization": "Bearer made-up"}] * 2
    assert all(b.closed for b in relay.opened)


def test_a_backend_that_dies_mid_sentence_still_ends_the_sentence(relay):
    """/tarot types along with the sound: without a last frame its text stops halfway."""
    relay.script = lambda said: [b"half", CUT]
    with relay.websocket_connect("/ws/hosaka", headers=OWNER) as ws:
        _say(ws, "one")
        assert ws.receive_bytes() == b"half"
        assert ws.receive_json() == {"type": "error", "detail": "tts upstream closed mid-utterance"}
        relay.script = lambda said: [b"whole", END]
        _say(ws, "two")                                       # on a new connection
        assert ws.receive_bytes() == b"whole"
    assert [b.url for b in relay.opened] == [HOME, HOME]


def test_speaking_over_a_sentence_drops_the_old_one_silently(relay):
    relay.script = lambda said: [b"old"] if said["text"] == "old" else [b"new", END]
    with relay.websocket_connect("/ws/hosaka", headers=OWNER) as ws:
        _say(ws, "old")
        assert ws.receive_bytes() == b"old"
        _say(ws, "new")
        assert ws.receive_bytes() == b"new"                   # no error frame for the old one
        assert ws.receive_text() == END
        assert [b.closed for b in relay.opened] == [True, False]


def test_a_backend_that_is_down_fails_only_its_own_sentence(relay):
    relay.down = {HOME}
    with relay.websocket_connect("/ws/hosaka", headers=OWNER) as ws:
        ws.send_text("not json")
        assert ws.receive_json()["detail"] == "bad request json"
        _say(ws, "one")
        assert ws.receive_json() == {"type": "error", "detail": "tts upstream unreachable"}
        _say(ws, "two", "glados")
        assert ws.receive_bytes() == b"two"


def test_everyone_sees_how_many_are_listening(relay):
    with relay.websocket_connect("/ws/hosaka/presence", headers=OWNER) as first:
        assert first.receive_json() == {"count": 1}
        with relay.websocket_connect("/ws/hosaka/presence", headers=OWNER) as second:
            assert first.receive_json() == second.receive_json() == {"count": 2}
        assert first.receive_json() == {"count": 1}


@pytest.fixture
def switch(relay, monkeypatch):
    """POST a switch; the box answers with `switch.answer` (an exception is raised)."""
    async def box(upstream, token, action):
        if isinstance(go.answer, Exception):
            raise go.answer
        return go.answer
    monkeypatch.setattr(routes_tts, "switch_mode", box)
    heard = asyncio.Queue()
    monkeypatch.setattr(routes_tts, "_mode_subscribers", [heard])

    def go(action):
        r = relay.post("/api/hosaka/mode", json={"action": action}, headers=OWNER)
        return r.status_code, r.json().get("mode")
    go.heard = heard
    return go


def test_a_switch_reaches_the_other_open_pages(switch):
    switch.answer = "homo"
    assert switch("homo") == (200, "homo")
    assert switch.heard.get_nowait() == "homo"


def test_a_refused_switch_changes_nothing(switch):
    switch.answer = routes_tts.UnsupportedMode()
    assert switch("lomo")[0] == 501
    assert switch("off with it")[0] == 400
    assert switch.heard.empty()


def test_loading_models_do_not_read_as_switched_off(relay, switch, monkeypatch):
    """Right after a switch the voices do not answer yet; the page must not flip back."""
    async def reported(upstream, token):
        return "homo"

    async def silent(upstream):
        return False
    monkeypatch.setattr(routes_tts, "fetch_mode", reported)
    monkeypatch.setattr(routes_tts, "_live", silent)
    before = relay.get("/api/hosaka/mode", headers=OWNER).json()["mode"]
    switch.answer = "homo"
    switch("homo")
    after = relay.get("/api/hosaka/mode", headers=OWNER).json()["mode"]
    assert before != "homo" and after == "homo"
