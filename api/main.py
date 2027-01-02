"""FastAPI entry point: app, lifespan, middleware, 401 redirects, wiring.

Routes live in routes_views.py (HTML) + routes_api.py (JSON); rendering in
pages.py; the routers themselves in routers.py. Importing the route modules
registers their decorators on those shared routers before include_router."""
import asyncio
import inspect
import mimetypes
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
import starlette.middleware.gzip as _gzip
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.datastructures import MutableHeaders

import app_paths  # FIRST: puts apps/*/api on sys.path (submodule apps)
from nudge_loop import _run_nudge_loop
from routes_graph import run_graph_warm_loop
from routes_nightfall import GameFiles
from discord_bot import _run_discord_bot
from phone_push import report_error, route_name, run_phone_push
from tarot.openings_loop import run_openings_loop
from routers import public, protected, guest_protected
from security_headers import SecurityHeadersMiddleware
from asset_version import VersionedAssetsMiddleware
import log_masking
from not_found import not_found_handler
import routes_views  # noqa: F401  — registers HTML routes on the shared routers
import routes_api    # noqa: F401  — registers JSON routes on the shared routers
import routes_morning  # noqa: F401  — POST /api/morning
import routes_tts    # noqa: F401  — registers the /tts page + WS reverse-proxy
import routes_graph  # noqa: F401  — registers /graph (graphify viz, scrubbed + restyled)
import routes_printer  # noqa: F401  — registers /printer + the ELEGOO printer reverse proxy
import routes_cc     # noqa: F401  — registers the sandboxed Claude Code sidecar routes (/api/cc/*)
import page_errors  # noqa: F401  — /api/page-error: pages report their own errors
import routes_status_notes  # noqa: F401  — owner notes under each service on /status (status-box/)
import routes_ytdlp  # noqa: F401  — registers /yt-dlp (a YouTube video's sound, fetched at home)
import routes_zombo  # noqa: F401  — registers /zombo (secret: gated, but linked from nowhere)
import routes_aspira  # noqa: F401  — registers /spire (+ the /aspira 301); lives in the apps/spire submodule
import routes_exec   # noqa: F401  — registers /api/exec/tool* (the sidecar runs Exec's card tools here)
import routes_legal  # noqa: F401  — /exec + /privacy: public pages for Google OAuth verification

log_masking.install()   # noodle slugs + draft tokens never reach the access log

# StaticFiles guesses MIME via mimetypes, which doesn't know woff2 -> it served
# them as application/octet-stream. Register the real types so the preload
# `type=font/woff2` matches and the gzip exclusion below can recognize them.
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")
# Web App Manifest -- iOS reads `scope`/`display` from it to keep home-screen
# launches chrome-less across in-scope navigation (legacy apple meta alone shows
# the Safari toolbar on every page load). Needs the real MIME or Safari ignores it.
mimetypes.add_type("application/manifest+json", ".webmanifest")
# .m4a (AAC) -- mimetypes maps it to audio/mpeg or octet-stream depending on the
# platform db; Safari/iOS refuse to play an <audio> served as octet-stream. Pin
# audio/mp4 so the /tarot ambient track plays everywhere.
mimetypes.add_type("audio/mp4", ".m4a")

# Starlette's GZipMiddleware only skips text/event-stream. Also skip already-
# compressed payloads -- re-gzipping a woff2/png/jpg/mp3 burns CPU and adds
# TTFB (a 2.3MB mp3) for ~zero size gain. SVG/TTF/WAV stay compressible.
# Older starlette reads this module global at response.start and matches by
# PREFIX ("font/woff" covers woff2, "video/" covers every video type); newer
# starlette matches an EXACT media type or a "type/*" wildcard and takes the
# list as a constructor kwarg (passed below) -- so both spellings are listed.
_gzip.DEFAULT_EXCLUDED_CONTENT_TYPES = (
    "text/event-stream",
    "font/woff", "font/woff2",
    "image/png", "image/jpeg", "image/gif", "image/webp", "image/avif",
    "image/vnd.microsoft.icon", "image/x-icon",
    "audio/mpeg", "audio/mp4", "audio/ogg", "audio/aac",
    "video/", "video/*",
    "application/zip", "application/gzip",
    # /printer/video MJPEG relay: gzip would buffer frames inside zlib and
    # stall the live camera; the type is a stream, never a document.
    "multipart/x-mixed-replace",
)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    nudge_task = asyncio.create_task(_run_nudge_loop())
    # /graph renders in 1.7-2.9s cold and the cache is per-process, so a
    # restart otherwise hands that wait to whoever opens it next.
    graph_warm_task = asyncio.create_task(run_graph_warm_loop())
    # Discord bridge — DMs nudges/monitor comments to Wai's phone and answers
    # DMs back. No-op unless DISCORD_BOT_TOKEN + DISCORD_USER_ID are set.
    discord_task = asyncio.create_task(_run_discord_bot())
    # Phone notifications via Wai's ntfy server (phone_push.py). No-op unless NTFY_URL + NTFY_TOKEN.
    phone_task = asyncio.create_task(run_phone_push())
    # Nightly (05:45 ET): probe the reader's voice and top the pre-generated
    # /tarot openings back up. In-process for the same reason as the nudge loop
    # -- a baked cron line would need an image rebuild to change.
    tarot_task = asyncio.create_task(run_openings_loop())
    yield
    nudge_task.cancel()
    graph_warm_task.cancel()
    discord_task.cancel()
    phone_task.cancel()
    tarot_task.cancel()


# No /docs, /redoc or /openapi.json: they were open to anyone and listed every route.
app = FastAPI(lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
# Newer starlette takes the exclusion list as a constructor kwarg whose default
# was bound at import time -- the module reassignment above is invisible to it
# (and /printer/video's MJPEG frames would be gzipped). Pass the list
# explicitly wherever the signature accepts it; older starlette (no kwarg)
# keeps reading the patched module global.
# Level 5, not the default 9: a third of the CPU on the board's JSON for 8% more bytes.
_gzip_kwargs = {"minimum_size": 1000, "compresslevel": 5}
if "exclude_content_types" in inspect.signature(GZipMiddleware.__init__).parameters:
    _gzip_kwargs["exclude_content_types"] = _gzip.DEFAULT_EXCLUDED_CONTENT_TYPES
# Innermost (registered first): rewrites every /<asset>?v= in an HTML body to
# the served file's content hash, BEFORE GZip compresses it (asset_version.py).
app.add_middleware(VersionedAssetsMiddleware)
app.add_middleware(GZipMiddleware, **_gzip_kwargs)


_STATIC_SUFFIXES = (".css", ".js", ".woff2", ".woff", ".ttf", ".otf",
                    ".png", ".jpg", ".jpeg", ".webp", ".svg", ".ico", ".mp3",
                    ".m4a", ".webmanifest")


class CacheControlMiddleware:
    # Static assets are content-versioned via ?v= query params (filled in with
    # the file's content hash at serve time -- asset_version.py), so cache them
    # hard and let the changed hash bust them — this kills the per-asset revalidation round-trip on
    # every navigation across the multi-page app. HTML shells embed live data,
    # so they stay no-cache. Unversioned static gets a 1-day safety TTL.
    # Nightfall serves its own bundle and manages its own caching.
    #
    # Pure ASGI (not BaseHTTPMiddleware): we only stamp a header on the
    # response.start message, never buffer the body via call_next. The old
    # BaseHTTPMiddleware form raised `RuntimeError: No response returned.`
    # (anyio.EndOfStream) every time a client dropped a long-lived SSE stream
    # (/api/monitor/stream, /api/hosaka/mode/stream) — hundreds of noise
    # tracebacks. Header-only ASGI has no call_next, so a disconnect can't
    # re-raise, and it never interferes with stream flushing.
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        query = scope.get("query_string", b"")

        async def send_wrapper(message):
            # /printer/* is an auth-gated reverse proxy whose upstream file
            # names look like public static assets (hashed .js/.css/.ttf) --
            # it sets its own private, no-cache (printer_proxy.CACHE_CONTROL).
            if (message["type"] == "http.response.start"
                    and not path.startswith(("/nightfall-game/", "/printer/"))):
                headers = MutableHeaders(raw=message["headers"])
                ctype = headers.get("content-type", "")
                if ctype.startswith("text/html"):
                    # a page that asked for no-store (noodle's: a draft token
                    # or a plain poll's title must not sit in the disk cache)
                    # keeps it; no-cache would have overwritten it
                    if "no-store" not in headers.get("cache-control", ""):
                        headers["Cache-Control"] = "no-cache"
                # Never an error (a 404 kept for a year outlives the missing file),
                # nor a response whose route chose its own caching.
                elif (path.endswith(_STATIC_SUFFIXES) and message["status"] < 400
                        and "cache-control" not in headers):
                    headers["Cache-Control"] = (
                        "public, max-age=31536000, immutable" if query
                        else "public, max-age=86400"
                    )
            await send(message)

        await self.app(scope, receive, send_wrapper)


# Registered after GZip so it stays the outermost http middleware (matches the
# old decorator order): it stamps the final response headers last.
app.add_middleware(CacheControlMiddleware)
app.add_middleware(SecurityHeadersMiddleware)   # HSTS, framing, nosniff (security_headers.py)


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    """A 500 for the browser as before, and a grouped, capped alert to Wai's phone."""
    report_error(request.method, route_name(request.scope), exc)
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


@app.exception_handler(401)
async def unauthorized_handler(request: Request, exc: HTTPException):
    accept = request.headers.get("accept", "")
    if "text/html" in accept:
        path = request.url.path
        # /printer matches EXACTLY: the page is guest-viewable, but its
        # sub-paths (the proxied SPA + file endpoints) are owner-only and must
        # bounce to the admin login, not the guest gate.
        if path.startswith(("/mtg", "/tarot", "/graph", "/UI", "/security",
                            "/nightfall", "/zombo", "/aspira", "/spire")) or path in (
                "/printer", "/noodle", "/noodle-tc", "/yt-dlp"):
            return RedirectResponse(f"/guest?next={path}", status_code=302)
        if request.method == "GET" and path not in ("/", "/login", "/guest"):
            full = path + ("?" + request.url.query if request.url.query else "")
            return RedirectResponse(f"/login?next={quote(full, safe='')}", status_code=302)
        return RedirectResponse("/login", status_code=302)
    return JSONResponse({"detail": "Unauthorized"}, status_code=401)


app.add_exception_handler(404, not_found_handler)   # a page for a browser, JSON for the rest

app.include_router(public)
app.include_router(protected)
app.include_router(guest_protected)
app.mount("/nightfall-game", GameFiles(directory="/app/nightfall"), name="nightfall")
# One "/" mount over the parent's web/ AND every app submodule's web/: Starlette
# walks `all_directories` in order, so asset URLs stay flat (/aspira-game.js)
# wherever the file lives, and the parent wins a name clash (pinned unique by
# tests/test_app_paths.py).
_web = app_paths.web_dirs()
_static = StaticFiles(directory=str(_web[0]), html=True)
_static.all_directories = [str(p) for p in _web]
app.mount("/", _static, name="static")
