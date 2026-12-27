"""Smoke-test fixtures.

These run against the LIVE app (the running container on :8080), not an
imported FastAPI instance — a smoke test's job is to prove the deployed
artifact actually serves: real templates render, graphify-out data is
present, routes are wired. Override the target with SMOKE_BASE_URL
(in the shell, or in .env for good).

Admin auth uses the Bearer-token path (`Authorization: Bearer <API_KEY>`), which
both require_auth and require_guest_auth accept. The guest tier is no longer a
shared bearer key — it's a Cloudflare Turnstile challenge, and each guest gets
their own random token — so guest tests ask the app for one with the owner key
(`guest_token()`, owner-only POST /api/guest/token) rather than solving a live
challenge. The cookie login sets a Secure cookie, which
httpx won't replay over plain-HTTP localhost, so these set it as a raw header.
"""
import hashlib
import os
import re
import sys
from pathlib import Path

import httpx
import pytest

# Root conftest (moved up from tests/ on 2026-10-14) so the fixtures reach the
# app submodules' suites too (apps/*/tests -- ARCHITECTURE.md §1e). The api/
# modules + every apps/*/api go on sys.path here, once, the way the container
# sees them: an app's python imports the parent's (auth, helpers, routers).
HOST_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(HOST_ROOT / "api"))
import app_paths  # noqa: E402,F401  -- appends apps/*/api
sys.path.append(str(HOST_ROOT / "scripts"))
from no_core_dumps import no_core_dumps  # noqa: E402

no_core_dumps()     # before any browser starts: a WebKit crash here once wrote 6 GB

_ENV_FILE = HOST_ROOT / ".env"

# The pre-commit hook runs this suite with git's own variables set (GIT_DIR, GIT_INDEX_FILE, ...;
# in a worktree they name the SHARED .git). A test that ran `git init` / `commit` in a scratch
# repo with them inherited acted on the real repo instead: on 2026-12-09 it set core.bare=true
# in the shared config and made a commit that deleted most of the tree. No test needs them, so
# none sees them; tests that run git also pass a GIT_*-free env of their own.
for _k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[_k]


def _key(name: str) -> str | None:
    """Env var first; fall back to the repo .env (same host, same secrets)."""
    if os.environ.get(name):
        return os.environ[name]
    if _ENV_FILE.exists():
        for line in _ENV_FILE.read_text().splitlines():
            line = line.strip()
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def smoke_target() -> str:
    """The running copy to test. A computer whose copy is not on :8080 names it in its .env."""
    return _key("SMOKE_BASE_URL") or "http://localhost:8080"


BASE_URL = smoke_target()
API_KEY = _key("API_KEY")

# ── rate-limit exemption: tests from this box must never fail on a limiter ───
# The server skips its per-IP rate limiters (tarot/mtg chat, noodle drafts and
# ask) for requests carrying x-ratelimit-exempt: sha256("ratelimit-exempt:" +
# API_KEY) — see auth.RATE_EXEMPT_TOKEN. Every httpx client the suite makes
# sends it (patched below); browser contexts add it only for requests to the
# app's own origin (browser fixture), never to CDNs or other hosts.
RL_EXEMPT = {"x-ratelimit-exempt": hashlib.sha256(f"ratelimit-exempt:{API_KEY}".encode()).hexdigest()} if API_KEY else {}
_httpx_init = httpx.Client.__init__


def _httpx_init_exempt(self, *a, **kw):
    kw["headers"] = {**RL_EXEMPT, **dict(kw.get("headers") or {})}
    _httpx_init(self, *a, **kw)


httpx.Client.__init__ = _httpx_init_exempt
TURNSTILE_SECRET = _key("TURNSTILE_SECRET")


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "browser: WebKit (playwright) tests — heavier than the HTTP smoke "
        "suite; excluded from the fast pre-commit gate via `-m 'not browser'`.")


@pytest.fixture(scope="session")
def base_url() -> str:
    """Probe the live app once; skip the whole suite if it isn't reachable.

    Another project on the same port FAILS it: on 2026-12-26 one held :8080 here,
    and its answers read as dozens of broken exec-fn routes."""
    try:
        login = httpx.get(f"{BASE_URL}/login", timeout=5.0)
    except httpx.HTTPError as e:
        pytest.skip(f"app not reachable at {BASE_URL}: {e}")
    if "/exec-skull.svg" not in login.text:
        pytest.fail(f"{BASE_URL} is not exec-fn (its /login has no exec-skull icon). "
                    "Set SMOKE_BASE_URL to a running exec-fn.", pytrace=False)
    return BASE_URL


@pytest.fixture
def client(base_url: str):
    # follow_redirects=False so a 401->/login redirect is asserted as the 302
    # it is, not silently followed to the 200 login page.
    with httpx.Client(base_url=base_url, follow_redirects=False, timeout=15.0) as c:
        yield c


@pytest.fixture
def admin_headers() -> dict:
    if not API_KEY:
        pytest.skip("API_KEY not set (env or .env) — cannot auth as admin")
    return {"Authorization": f"Bearer {API_KEY}", "Accept": "text/html"}


_GUEST_TOKENS: dict = {}


def guest_token(base_url: str = BASE_URL) -> str:
    """A guest_session token from the app under test (one per run and target), as a
    Turnstile solve would set it: owner-only POST /api/guest/token, valid one day.
    Used by the guest fixtures here and by the apps' browser tests."""
    if not API_KEY:
        pytest.skip("API_KEY not set (env or .env) — cannot mint a guest token")
    if base_url not in _GUEST_TOKENS:
        r = httpx.post(f"{base_url}/api/guest/token", timeout=15.0,
                       headers={"Authorization": f"Bearer {API_KEY}"})
        r.raise_for_status()
        _GUEST_TOKENS[base_url] = r.json()["token"]
    return _GUEST_TOKENS[base_url]


@pytest.fixture
def guest_cookie(base_url: str) -> dict:
    """Guest tier via the guest_session cookie a real Turnstile solve would set.
    Secure cookie → raw header."""
    return {"Cookie": f"guest_session={guest_token(base_url)}", "Accept": "text/html"}


@pytest.fixture
def admin_cookie() -> dict:
    """Full-auth via the SESSION COOKIE (what a real logged-in browser sends).

    Some pages branch their guest/non-guest rendering on the cookie, not the
    Bearer header (e.g. /UI, /tarot decide the nav + Exec bubble from it), so
    cookie auth is the faithful tier for wiring tests. The cookie is normally
    Secure (httpx won't replay it over plain HTTP), so set it as a raw header.
    """
    if not API_KEY:
        pytest.skip("API_KEY not set (env or .env) — cannot auth as admin")
    token = hashlib.sha256(f"session:{API_KEY}".encode()).hexdigest()
    return {"Cookie": f"session={token}", "Accept": "text/html"}


# A browser GET sends this; it's what flips the 401 handler from JSON to a
# login redirect, so the no-auth page tests must send it.
HTML_ACCEPT = {"Accept": "text/html"}


# ── shared WebKit browser (playwright) ───────────────────────────────────────
# ONE sync_playwright + one WebKit launch for the whole session, shared by every
# `browser`-marked file. Each file used to define its own session-scoped
# sync_playwright().start(); with two such files collected together the second
# start() raised "Playwright Sync API inside the asyncio loop" (the first
# instance's loop is still live), so a full `pytest tests/` run errored every
# tarot test. Hoisting the fixtures here means a single start per session — no
# duplicate, no collision — and a single browser launch (faster).
@pytest.fixture(scope="session")
def _playwright():
    pw_api = pytest.importorskip("playwright.sync_api")
    pw = pw_api.sync_playwright().start()
    yield pw
    pw.stop()


# That one live Playwright loop is RUNNING on the main thread for the rest of
# the session, so a plain asyncio.run() in any test collected after the first
# browser file raised "asyncio.run() cannot be called from a running event
# loop" -- test_exec_context failed only in a mixed run (2026-11-18). While a
# loop is running here, asyncio.run hands the coroutine to a fresh thread with
# its own loop; with none running it is left exactly as it is.
@pytest.fixture(autouse=True)
def _asyncio_run_beside_playwright(monkeypatch):
    import asyncio
    import concurrent.futures

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return
    real_run = asyncio.run

    def run_in_thread(coro, **kw):
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            return pool.submit(real_run, coro, **kw).result()

    monkeypatch.setattr(asyncio, "run", run_in_thread)


# TESTS ARE MUTED (owner rule, 2026-11-18: tests are muted by default). WebKit
# has no --mute-audio, so every page gets this before its own scripts: each
# AudioContext plays through a zero gain and media elements start muted.
MUTE_JS = r"""(() => {
  const A = window.AudioContext || window.webkitAudioContext;
  if (A) {
    class M extends A {
      constructor(...a) {
        super(...a);
        const g = A.prototype.createGain.call(this);
        g.gain.value = 0;
        const real = Object.getOwnPropertyDescriptor(BaseAudioContext.prototype, "destination");
        g.connect(real.get.call(this));
        Object.defineProperty(this, "destination", { get: () => g });
      }
    }
    window.AudioContext = M;
    if (window.webkitAudioContext) window.webkitAudioContext = M;
  }
  const play = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function (...a) {
    this.muted = true;
    return play.apply(this, a);
  };
})();"""


@pytest.fixture(scope="session")
def browser(_playwright):
    from playwright.sync_api import Error as PWError

    try:
        b = _playwright.webkit.launch()
    except PWError as e:
        pytest.skip(f"WebKit not installed (run: .venv/bin/playwright install webkit): {e}")
    yield _ExemptBrowser(b, BASE_URL)
    b.close()


class _ExemptBrowser:
    """The real Browser, except every new_context() adds the rate-limit
    exemption header to requests for the app's own origin only."""

    def __init__(self, b, base_url):
        self._b, self._origin = b, base_url.rstrip("/")

    def __getattr__(self, name):
        return getattr(self._b, name)

    def new_page(self, *a, **kw):
        # a page in its own context, through new_context above (so it gets the
        # same CSP bypass and rate-limit exemption); closing it closes both
        ctx = self.new_context(*a, **kw)
        page = ctx.new_page()
        page.on("close", lambda _: ctx.close())
        return page

    def new_context(self, *a, **kw):
        # Playwright's wait_for_function compiles its STRING predicate in the
        # page each time it polls, and a strict Content-Security-Policy (noodle's
        # vote page: no eval) refuses that -- WebKit's bypass_csp covers only the
        # first evaluation. So the suites strip the CSP header off PAGE documents
        # here, in the harness; tests/test_noodle_browser_csp.py passes
        # bypass_csp=False to keep it and polls from Python instead.
        keep_csp = kw.get("bypass_csp") is False
        kw.setdefault("bypass_csp", True)
        ctx = self._b.new_context(*a, **kw)
        ctx.add_init_script(MUTE_JS)  # tests are silent (see MUTE_JS)

        def _route(route):
            headers = {**route.request.headers, **RL_EXEMPT}
            if keep_csp or route.request.resource_type != "document":
                route.continue_(headers=headers)
                return
            resp = route.fetch(headers=headers)
            hdrs = {k: v for k, v in resp.headers.items() if k.lower() != "content-security-policy"}
            # The vote page ALSO bakes its CSP into a <meta>; that no-eval policy
            # blocks wait_for_function even with the header gone (WebKit enforces a
            # meta CSP regardless of bypass_csp), so strip the tag from the
            # document too. A page without one is unchanged.
            body = re.sub(rb'(?i)<meta http-equiv="Content-Security-Policy"[^>]*>', b"", resp.body())
            route.fulfill(response=resp, headers=hdrs, body=body)
        ctx.route(self._origin + "/**", _route)
        return ctx


# ── a live Noodle poll for the smoke + browser tests ─────────────────────────
# ONE reusable poll titled __smoke__, created on first need and found again
# after that, so repeated runs don't pile test polls into the owner's list.
NOODLE_SMOKE_TITLE = "__smoke__"


@pytest.fixture(scope="session")
def noodle_slug(base_url):
    """A FRESH poll for this test session, deleted after it. It used to be one
    shared "__smoke__" poll found by title, and every run inherited the last
    run's state -- who hosted it, what was offered -- so tests failed or passed
    by the order they last ran in."""
    if not API_KEY:
        pytest.skip("API_KEY not set (env or .env) -- cannot create a noodle poll")
    auth = {"Authorization": f"Bearer {API_KEY}"}
    with httpx.Client(base_url=base_url, timeout=15.0) as c:
        r = c.post("/api/noodle-polls", headers=auth, json={"title": NOODLE_SMOKE_TITLE})
        r.raise_for_status()
        slug = r.json()["slug"]
    yield slug
    with httpx.Client(base_url=base_url, timeout=15.0) as c:
        c.delete(f"/api/noodle-polls/{slug}", headers=auth)
