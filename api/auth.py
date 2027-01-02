import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

import httpx
from fastapi import Cookie, HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

API_KEY = os.environ["API_KEY"]
TURNSTILE_SITE_KEY = os.environ["TURNSTILE_SITE_KEY"]
TURNSTILE_SECRET = os.environ["TURNSTILE_SECRET"]

SESSION_TOKEN = hashlib.sha256(f"session:{API_KEY}".encode()).hexdigest()
# Requests carrying x-ratelimit-exempt: <this> skip the per-IP rate limiters
# (tarot/mtg chat, noodle drafts/ask). Only the test suite on this box sends
# it: tests must never fail because a busy hour of runs spent the limit.
RATE_EXEMPT_TOKEN = hashlib.sha256(f"ratelimit-exempt:{API_KEY}".encode()).hexdigest()


def same_secret(given, secret: str) -> bool:
    """Constant-time equality for text a caller sent. compare_digest on `str` raises
    TypeError for any non-ASCII character, so one odd byte in a cookie or header was a
    500 (and an error alert) instead of a 401. An uploaded file in a form field is not
    text and never matches."""
    if not isinstance(given, str):
        return False
    return hmac.compare_digest(given.encode("utf-8", "surrogatepass"), secret.encode())


def rate_exempt(request) -> bool:
    return same_secret(request.headers.get("x-ratelimit-exempt", ""), RATE_EXEMPT_TOKEN)
# How long a login sticks. The owner token above is DERIVED from server env and
# the guest tokens below are stored, so both survive every restart — what was
# ending the session was the cookie
# itself: set with no max-age, it is a browser-session cookie the browser drops
# when its session ends (a phone evicting the tab, a standalone PWA being killed),
# which reads as "the server logged me out". 400 days is the ceiling Chrome and
# Safari clamp any cookie to, and the same value the nightfall `nf_save` cookie
# already uses. Safari's 7-day ITP cap applies to script-written cookies, not to
# these — they are HttpOnly, set by the server.
SESSION_MAX_AGE = 400 * 86400

_TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

bearer = HTTPBearer(auto_error=False)

# ── guest sessions ─────────────────────────────────────────────────────────────
# Each guest who solves the Turnstile challenge at POST /guest gets their OWN random
# token (2026-12-09; it used to be one token derived from the Turnstile secret,
# shared by every guest and valid until that secret rotated). The server keeps only
# sha256(token) -> expiry (epoch seconds) in data/guest_sessions.json, so a copy of
# the file is not a login, one guest can be cut off by deleting their line, and all
# guests by deleting the file. Expired entries are dropped on the next issue.
GUEST_STORE = Path(os.environ.get("GUEST_SESSION_STORE", "/app/data/guest_sessions.json"))
_guest_lock = threading.Lock()
_guest_cache: dict = {"mtime": None, "tokens": {}}


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _guest_tokens() -> dict:
    """The stored digests, re-read when the file changed (another worker issued one).
    Caller holds _guest_lock."""
    try:
        mtime = GUEST_STORE.stat().st_mtime_ns
    except OSError:
        _guest_cache.update(mtime=None, tokens={})
        return _guest_cache["tokens"]
    if mtime != _guest_cache["mtime"]:
        try:
            tokens = json.loads(GUEST_STORE.read_text())
        except (OSError, ValueError):
            tokens = {}
        _guest_cache.update(mtime=mtime, tokens=tokens if isinstance(tokens, dict) else {})
    return _guest_cache["tokens"]


def issue_guest_token(ttl: int = SESSION_MAX_AGE) -> str:
    """A new random guest token, valid `ttl` seconds; only its digest is stored."""
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _guest_lock:
        live = {h: exp for h, exp in _guest_tokens().items()
                if isinstance(exp, (int, float)) and exp > now}
        live[_digest(token)] = int(now + ttl)
        GUEST_STORE.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=GUEST_STORE.parent, suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump(live, f)
        os.replace(tmp, GUEST_STORE)
        _guest_cache.update(mtime=GUEST_STORE.stat().st_mtime_ns, tokens=live)
    return token


def is_guest_session(token: Optional[str]) -> bool:
    """True iff `token` is a guest token this server issued and it has not expired."""
    if not token or len(token) > 128:
        return False
    with _guest_lock:
        exp = _guest_tokens().get(_digest(token))
    return isinstance(exp, (int, float)) and exp > time.time()


async def verify_turnstile(token: str, remoteip: Optional[str] = None) -> bool:
    """True iff Cloudflare attests the Turnstile token. Empty token short-circuits
    (no network call) so a missing/blank field is a fast 401."""
    if not token:
        return False
    data = {"secret": TURNSTILE_SECRET, "response": token}
    if remoteip:
        data["remoteip"] = remoteip
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.post(_TURNSTILE_VERIFY_URL, data=data)
        return bool(r.json().get("success"))
    except (httpx.HTTPError, ValueError):
        return False


def is_owner(request) -> bool:
    """Full-session cookie or the admin bearer, for a route guests share with the owner."""
    if same_secret(request.cookies.get("session"), SESSION_TOKEN):
        return True
    header = request.headers.get("authorization", "")
    return header.startswith("Bearer ") and same_secret(header[7:], API_KEY)


def require_auth(
    session: Optional[str] = Cookie(default=None),
    credentials: Optional[HTTPAuthorizationCredentials] = Security(bearer),
):
    if same_secret(session, SESSION_TOKEN):
        return
    if credentials and same_secret(credentials.credentials, API_KEY):
        return
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")


def require_guest_auth(
    session: Optional[str] = Cookie(default=None),
    guest_session: Optional[str] = Cookie(default=None),
    credentials: Optional[HTTPAuthorizationCredentials] = Security(bearer),
):
    if same_secret(session, SESSION_TOKEN):
        return
    if is_guest_session(guest_session):
        return
    if credentials and same_secret(credentials.credentials, API_KEY):
        return
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
