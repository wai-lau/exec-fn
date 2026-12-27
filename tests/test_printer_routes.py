"""The /printer routes (api/routes_printer.py): who may look, who may drive, what is relayed.

The printer, its camera and its control socket are stand-ins: no test reaches the real machine."""
import asyncio
import os
import signal
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _name in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_name, "test")
import auth  # noqa: E402
import routes_printer  # noqa: E402

OWNER = {"cookie": f"session={auth.SESSION_TOKEN}"}
BEARER = {"authorization": f"Bearer {auth.API_KEY}"}
CUT = "the printer hangs up"
real_client = httpx.AsyncClient


class Body(httpx.AsyncByteStream):
    """A printer's answer that is still open until the relay closes it."""

    def __init__(self, *chunks):
        self.chunks, self.closed = chunks, False

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk

    async def aclose(self):
        self.closed = True


class Camera:
    def __init__(self):
        self.room, self.frame, self.asked = True, (7, b"jpeg"), []

    def can_admit(self):
        return self.room

    async def next_frame(self, after):
        self.asked.append(after)
        return self.frame

    async def frames(self, min_interval):
        self.asked.append(min_interval)
        yield b"--printerframe"


class Socket:
    """The printer's control socket: it says `greeting`, then echoes, and hangs up on "bye"."""

    def __init__(self, *greeting):
        self.got, self.closed, self.frames = [], False, asyncio.Queue()
        for frame in greeting:
            self.frames.put_nowait(frame)

    async def send(self, frame):
        self.got.append(frame)
        self.frames.put_nowait(CUT if frame == "bye" else frame)

    async def close(self):
        self.closed = True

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
def site(monkeypatch, tmp_path):
    """`site.answer` is what the printer says to a request, `site.seen` what reached it."""
    async def printer(request):
        client.seen.append((request, await request.aread()))
        return client.answer(request)

    async def connect(url, **_):
        if client.socket is None:
            raise OSError("refused")
        client.dialled.append(url)
        return client.socket

    monkeypatch.setattr(auth, "GUEST_STORE", tmp_path / "guests.json")
    monkeypatch.setattr(routes_printer.httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(printer), **kw))
    monkeypatch.setattr(routes_printer.websockets, "connect", connect)
    monkeypatch.setattr(routes_printer, "camera", Camera())
    monkeypatch.setattr(routes_printer, "_UPSTREAM", "printer:81")
    monkeypatch.setattr(routes_printer, "_WS_UPSTREAM", "printer:3030")
    app = FastAPI()     # the order of main.py: the owner's catch-all comes before the guest routes
    for router in (routes_printer.public, routes_printer.protected, routes_printer.guest_protected):
        app.include_router(router)
    client = TestClient(app)
    client.seen, client.dialled, client.socket = [], [], None
    client.answer = lambda request: httpx.Response(200, stream=Body(b"ok"))
    client.guest = {"cookie": f"guest_session={auth.issue_guest_token()}"}
    return client


def _off(request):
    raise httpx.ConnectError("no route")


def _serve(site, body, **headers):
    stream = Body(*body)
    site.answer = lambda request: httpx.Response(200, headers=headers, stream=stream)
    return stream


# Who may look, who may drive

@pytest.mark.parametrize("method", routes_printer._PROXY_METHODS)
def test_a_guest_request_never_reaches_the_printer(site, method):
    for who in (site.guest, {}, {"authorization": "Bearer wrong"}):
        reply = site.request(method, "/printer/uploadFile/upload", headers=who)
        assert reply.status_code == 401
    assert site.seen == []


def test_a_guest_cannot_open_the_control_socket(site):
    site.socket = Socket()
    for who in (site.guest, {}, {"cookie": "session=wrong"}):
        with pytest.raises(WebSocketDisconnect) as gone:
            with site.websocket_connect("/ws/printer", headers=who):
                pass
        assert gone.value.code == 1008
    assert site.dialled == []


@pytest.mark.parametrize("path", ["/printer/video", "/printer/frame"])
def test_the_camera_is_for_the_owner_and_guests(site, path):
    for who in (OWNER, BEARER, site.guest):
        assert site.get(path, headers=who).status_code == 200
    asked = len(routes_printer.camera.asked)
    for who in ({}, {"cookie": "guest_session=made-up"}, {"authorization": "Bearer wrong"}):
        assert site.get(path, headers=who).status_code == 401
    assert len(routes_printer.camera.asked) == asked == 3
    routes_printer.camera.room = False
    assert site.get(path, headers=site.guest).status_code == 503
    assert site.seen == []      # the camera paths are not passed on to the printer's own site


def test_only_a_guest_gets_the_slower_video(site):
    for who in (OWNER, site.guest):
        reply = site.get("/printer/video", headers=who)
        assert reply.content == b"--printerframe"
        assert reply.headers["x-accel-buffering"] == "no"
    assert routes_printer.camera.asked == [0.0, routes_printer.GUEST_FRAME_INTERVAL]


def test_one_frame_carries_its_number_and_no_news_is_an_empty_answer(site):
    reply = site.get("/printer/frame?after=6", headers=site.guest)
    assert (reply.content, reply.headers["x-frame-seq"]) == (b"jpeg", "7")
    assert reply.headers["content-type"] == "image/jpeg"
    routes_printer.camera.frame = None
    empty = site.get("/printer/frame?after=7", headers=site.guest)
    assert (empty.status_code, empty.content) == (204, b"")
    assert routes_printer.camera.asked == [6, 7]
    assert {reply.headers["cache-control"], empty.headers["cache-control"]} == {"no-store"}


# The printer's own site, passed on to the owner

def test_a_request_is_passed_on_without_the_login(site):
    reply = site.post("/printer/uploadFile/upload?part=2", content=b"gcode",
                      headers={**OWNER, **BEARER, "content-type": "text/plain"})
    assert reply.content == b"ok"
    (request, body), = site.seen
    assert request.method == "POST"
    assert str(request.url) == "http://printer:81/uploadFile/upload?part=2"
    assert (body, request.headers["content-length"]) == (b"gcode", "5")
    assert "cookie" not in request.headers and "authorization" not in request.headers


def test_an_upload_of_unknown_length_reaches_the_printer_with_one(site):
    """The printer's small web server is not trusted with a body sent in chunks."""
    site.post("/printer/uploadFile/upload", content=iter([b"gc", b"ode"]), headers=OWNER)
    (request, body), = site.seen
    assert (body, request.headers["content-length"]) == (b"gcode", "5")
    assert "transfer-encoding" not in request.headers


@pytest.mark.parametrize("kind, sent, shown", [
    ("text/html", b'<base href="/">', b'<base href="/printer/">'),
    ("application/javascript", b'"/assets/a.png"', b'"/printer/assets/a.png"'),
    ("image/png", b'"/assets/a.png"', b'"/assets/a.png"'),
])
def test_pages_and_scripts_are_rewritten_and_the_rest_is_not(site, kind, sent, shown):
    stream = _serve(site, (sent[:9], sent[9:]), **{"content-type": kind})
    reply = site.get("/printer/x", headers=OWNER)
    assert reply.content == shown
    assert reply.headers["cache-control"] == "private, no-cache"
    assert stream.closed


def test_a_download_the_browser_gives_up_on_is_dropped_at_the_printer(site):
    stream = _serve(site, (b"first", b"second"))

    async def leave_after_the_first_piece():
        client = routes_printer.httpx.AsyncClient()
        reply = await client.send(client.build_request("GET", "http://printer:81/"), stream=True)
        relay = routes_printer._stream(client, reply)
        assert await anext(relay) == b"first"
        assert not stream.closed
        await relay.aclose()
        return client.is_closed
    assert asyncio.run(leave_after_the_first_piece()) and stream.closed


def test_a_copy_the_browser_still_has_is_not_sent_again(site):
    page = {"content-type": "text/html", "etag": '"v1"'}
    _serve(site, (b"page",), **page)
    tag = site.get("/printer/", headers=OWNER).headers["etag"]
    stream = _serve(site, (b"page",), **page)
    again = site.get("/printer/", headers={**OWNER, "if-none-match": tag})
    assert (again.status_code, again.content, again.headers["etag"]) == (304, b"", tag)
    assert stream.closed
    assert "if-none-match" not in site.seen[-1][0].headers
    # The printer's own tag is from before the rewrite, so a copy with that one is out of date.
    _serve(site, (b"page",), **page)
    assert site.get("/printer/", headers={**OWNER, "if-none-match": '"v1"'}).status_code == 200


def test_an_error_from_the_printer_keeps_its_status(site):
    site.answer = lambda request: httpx.Response(
        404, headers={"content-type": "text/html", "etag": '"v1"'}, stream=Body(b"gone"))
    reply = site.get("/printer/x", headers={**OWNER, "if-none-match": "*"})
    assert (reply.status_code, reply.content) == (404, b"gone")


def test_a_printer_that_is_off_says_so(site):
    site.answer = _off
    reply = site.get("/printer/", headers=OWNER)
    assert (reply.status_code, reply.json()["detail"]) == (503, "printer offline")


@pytest.mark.parametrize("answer, ok", [
    (lambda request: httpx.Response(200), True),
    (lambda request: httpx.Response(502), False),
    (_off, False),
])
def test_health_is_whether_the_printer_answers(site, answer, ok):
    site.answer = answer
    reply = site.get("/api/printer/health", headers=site.guest)
    assert (reply.status_code, reply.json()) == (200 if ok else 503, {"ok": ok})


# The control socket

def test_the_owner_talks_to_the_printer_both_ways(site):
    site.socket = Socket('{"VideoUrl":"192.168.1.9:3031/video"}')
    with site.websocket_connect("/ws/printer", headers=OWNER) as ws:
        assert ws.receive_text() == '{"VideoUrl":"/printer/video"}'
        ws.send_text("home")
        assert ws.receive_text() == "home"
        ws.send_bytes(b"\x00\x01")
        assert ws.receive_bytes() == b"\x00\x01"
    assert site.dialled == ["ws://printer:3030/websocket"]
    assert site.socket.got == ["home", b"\x00\x01"]
    assert site.socket.closed       # a closed tab must not hold one of the printer's few sockets


@pytest.mark.parametrize("up, code", [(True, 1000), (False, 1011)])
def test_the_page_is_told_when_the_printer_hangs_up_or_is_off(site, up, code):
    site.socket = Socket() if up else None
    with site.websocket_connect("/ws/printer", headers=OWNER) as ws:
        if up:
            ws.send_text("bye")
        with pytest.raises(WebSocketDisconnect) as gone:
            ws.receive_text()
    assert gone.value.code == code
    assert not up or site.socket.closed
