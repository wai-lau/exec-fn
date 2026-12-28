"""Per-guest random session tokens (api/auth.py; owner rule, 2026-12-09).

Every guest used to get the same cookie value, sha256("guest:" + TURNSTILE_SECRET), valid 400
days and changed only by rotating that secret. Now each Turnstile solve issues its own random
token and the server stores only its digest and expiry.
"""
import asyncio
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import parse_qsl

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import auth  # noqa: E402
from conftest import TURNSTILE_SECRET  # noqa: E402


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "guest_sessions.json"
    monkeypatch.setattr(auth, "GUEST_STORE", path)
    monkeypatch.setattr(auth, "_guest_cache", {"mtime": None, "tokens": {}})
    return path


def test_each_guest_gets_a_different_token_and_both_work(store):
    a, b = auth.issue_guest_token(), auth.issue_guest_token()
    assert a != b and len(a) >= 40
    assert auth.is_guest_session(a) and auth.is_guest_session(b)


def test_unknown_empty_and_oversized_tokens_are_refused(store):
    auth.issue_guest_token()
    for bad in (None, "", "x" * 43, "a" * 500):
        assert not auth.is_guest_session(bad)


def test_the_old_shared_derived_token_no_longer_works(store):
    auth.issue_guest_token()
    old = hashlib.sha256(f"guest:{os.environ['TURNSTILE_SECRET']}".encode()).hexdigest()
    assert not auth.is_guest_session(old)


def test_only_digests_are_stored(store):
    tok = auth.issue_guest_token()
    saved = json.loads(store.read_text())
    assert tok not in store.read_text()
    assert list(saved) == [hashlib.sha256(tok.encode()).hexdigest()]


def test_expired_tokens_stop_working_and_are_dropped(store, monkeypatch):
    old = auth.issue_guest_token(ttl=60)
    now = time.time()
    monkeypatch.setattr(auth.time, "time", lambda: now + 120)
    assert not auth.is_guest_session(old)
    auth.issue_guest_token()
    assert hashlib.sha256(old.encode()).hexdigest() not in json.loads(store.read_text())


def test_a_token_issued_by_another_worker_is_seen(store):
    tok = auth.issue_guest_token()
    auth._guest_cache.update(mtime=None, tokens={})   # a worker that has not read the file yet
    assert auth.is_guest_session(tok)


def test_deleting_the_store_ends_every_guest_session(store):
    tok = auth.issue_guest_token()
    store.unlink()
    assert not auth.is_guest_session(tok)


# ── against the live app ──────────────────────────────────────────────────────

def test_minted_guest_cookie_opens_a_guest_page(client, guest_cookie):
    assert client.get("/mtg", headers=guest_cookie).status_code == 200


def test_old_derived_cookie_is_refused_live(client):
    if not TURNSTILE_SECRET:
        pytest.skip("TURNSTILE_SECRET not set (env or .env)")
    old = hashlib.sha256(f"guest:{TURNSTILE_SECRET}".encode()).hexdigest()
    r = client.get("/mtg", headers={"Cookie": f"guest_session={old}", "Accept": "text/html"})
    assert r.status_code in (302, 303, 401)


def test_minting_is_owner_only(client, guest_cookie):
    assert client.post("/api/guest/token").status_code == 401
    r = client.post("/api/guest/token", headers=guest_cookie)
    assert r.status_code in (302, 303, 401) and "token" not in r.text   # HTML accept -> login


def test_failed_turnstile_sets_no_guest_cookie(client):
    r = client.post("/guest", data={"cf-turnstile-response": "", "next": "/mtg"})
    assert r.status_code == 401
    assert "guest_session=" not in r.headers.get("set-cookie", "")


# ── the Turnstile check itself (Cloudflare faked) ────────────────────────────

@pytest.fixture
def cloudflare(monkeypatch):
    sent = []

    def answers(reply):
        def handle(request):
            sent.append(dict(parse_qsl(request.content.decode())))
            if isinstance(reply, Exception):
                raise reply
            return httpx.Response(200, content=reply)
        real = httpx.AsyncClient
        monkeypatch.setattr(auth.httpx, "AsyncClient",
                            lambda **kw: real(transport=httpx.MockTransport(handle), **kw))
        return sent
    return answers


@pytest.mark.parametrize("reply, passed", [
    (b'{"success": true}', True), (b'{"success": false}', False), (b"{}", False),
    (b"<html>down</html>", False), (httpx.ConnectError("down"), False),
    (httpx.ReadTimeout("slow"), False)])
def test_only_a_plain_yes_from_cloudflare_lets_a_guest_in(cloudflare, reply, passed):
    sent = cloudflare(reply)
    assert asyncio.run(auth.verify_turnstile("tok", "203.0.113.9")) is passed
    assert sent == [{"secret": auth.TURNSTILE_SECRET, "response": "tok",
                     "remoteip": "203.0.113.9"}]


def test_no_token_is_a_no_without_asking(cloudflare):
    sent = cloudflare(b'{"success": true}')
    assert asyncio.run(auth.verify_turnstile("")) is False and sent == []
    assert asyncio.run(auth.verify_turnstile("tok")) is True and "remoteip" not in sent[0]
