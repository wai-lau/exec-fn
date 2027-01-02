"""HTML page routes + the read-only data GETs that back them.

Public landing/login/guest, the planning + utility pages, and the small
view-data endpoints (color usage, debug logs, tarot readings). Mutating JSON
routes live in routes_api.py."""
import re
import json
import glob
import html
from pathlib import Path
from urllib.parse import quote

from fastapi import Request, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse

import app_paths
from routers import public, protected, guest_protected
from pages import (
    _render_page, _tmpl, _index_pages, _build_nav,
    _CHROME_LINK, _FONT_PRELOAD, _STATIC_INDEX, _APPLE_WEBAPP_META, _CRT_FX,
    _NAV_HREFS, _NAV_ICONS, _NAV_LABELS,
)
from helpers import DATA_DIR
from auth import (SESSION_TOKEN, SESSION_MAX_AGE, TURNSTILE_SITE_KEY, API_KEY, verify_turnstile,
                  issue_guest_token, same_secret)
from routes_nightfall import build_nightfall_html, save_identity, set_guest_cookie
from security import render_security, load_security_data


# ── public: landing + auth ──────────────────────────────────────────────────

_GUEST_NEXT_ALLOWED = {"/mtg", "/tarot", "/nightfall", "/graph", "/UI", "/security",
                       "/printer", "/zombo", "/noodle", "/noodle-tc", "/spire", "/yt-dlp"}


def _safe_next(value: str, default: str = "/mtg") -> str:
    """Restrict redirect targets to the known guest-accessible page set."""
    return value if value in _GUEST_NEXT_ALLOWED else default


def _safe_local_path(value: str, default: str = "/rd") -> str:
    """Same-origin redirect guard: accept only a leading-slash relative path,
    rejecting protocol-relative (`//`, `/\\`) targets that escape the origin.
    A bare `/` collapses to the default so an authed visitor can't loop back
    onto the login screen."""
    v = (value or "").strip()
    if not v.startswith("/") or v.startswith("//") or v.startswith("/\\") or v == "/":
        return default
    return v


_LANDING_LINK = '<link rel="stylesheet" href="/landing.css?v=21">'
_LANDING_SCRIPT = '<script src="/crt-lite.js?v=2"></script><script src="/landing-wheel.js?v=10"></script>'

# Landing nav icons ordered by icon hue: recruiter 36° (Sentinel orange "file"
# tile) -> security 36° (same orange, with a blue secondary that leans it
# toward what follows) -> tv 57° (yellow Sonar
# tile) -> graph 171° (teal) ->
# nightfall 194° (cyan) -> printer 206° (blue bitman tile) -> ui 226° (blue) ->
# mtg 261° (purple) -> tarot 351° (pink). aspira (the green Tower sprite, ~150°)
# sits between security and graph. (hosaka left the landing 2026-11-10: owner-only.)
_LANDING_HUE_ORDER = ["recruiter", "security", "tv", "aspira", "graph", "nightfall", "noodle", "printer", "ui", "mtg", "tarot"]

# The name each section goes by, shown under its nav code. Not the code and not
# a sentence -- the thing's own title. One per _LANDING_HUE_ORDER section.
_LANDING_BLURBS = {
    "printer": "Thermoplastic Extruder",
    "graph": "Construct Graph",
    "nightfall": "The Nightfall Incident",
    "ui": "Human-Machine Protocol",
    "mtg": "The Magician",
    "tarot": "Seventy-Eight Gates",
    "recruiter": "Résumé",
    "security": "Crawlers",
    "noodle": "noodle",
    "aspira": "The Spire",
    "tv": "Broadcast",
}

# One plain line under each title saying what the thing actually is.
_LANDING_DESCS = {
    "printer": "Spinning a web over forty slices of concrete.",
    "graph": "Files and functions as nodes, referenced by edges.",
    "nightfall": "Archive of one of my favourite Flash games.",
    "ui": "UI design reference, color and structure.",
    "mtg": "Rules assistant for MtG.",
    "tarot": "Introspection from chaos.",
    "recruiter": "Everyone needs a plug.",
    "security": "Someone's watching.",
    "noodle": "Find a time everyone can make.",
    "aspira": "Inspired by Flash games of another time.",
    "tv": "Media server on the home PC.",
}
_RECRUITER_LINK = '<link rel="stylesheet" href="/recruiter.css?v=29">'

# preload the two Latin-subset woff2 weights so they download in parallel with
# the CSS instead of after it (font fetch is otherwise gated on CSS parse). Both
# ~60KB; crossorigin required for the preload to match the @font-face fetch.
_RECRUITER_FONT_PRELOAD = (
    '<link rel="preload" href="/fonts/iosevka-cv-500.woff2?v=1" as="font" type="font/woff2" crossorigin>'
    '<link rel="preload" href="/fonts/iosevka-cv-700.woff2?v=1" as="font" type="font/woff2" crossorigin>'
)

# ✦ favicon for /recruiter — an inline SVG data URI (green), replacing the
# site's default favicon.png on this page only.
_RECRUITER_FAVICON = (
    '<link rel="icon" href="data:image/svg+xml,'
    "%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%2016%2016'%3E"
    "%3Ctext%20x='8'%20y='13'%20font-size='15'%20text-anchor='middle'%20fill='%2322a559'%3E"
    '%E2%9C%A6%3C/text%3E%3C/svg%3E">'
)


def _landing_html() -> str:
    """Public landing page: non-admin sections only, as a vertical carousel
    wheel of icons, with cyberpunk CRT/scan/neon animations.

    Every section is emitted, in hue order, but landing.css/landing-wheel.js
    only ever show FIVE at a time -- the active one plus two rings each side.
    That is what makes the page fit a phone: the old full-height column of all
    eight ran taller than the viewport and clipped the last two outright.
    """
    _, bare = _index_pages()
    links = []
    for label in _LANDING_HUE_ORDER:
        href = _NAV_HREFS.get(label, f"/{label}")
        icon = _NAV_ICONS.get(label, label)
        # the nav code, same everywhere -- nightfall reads "12AM" here too, so a
        # section is called one thing on the landing and in the bottom nav
        text = _NAV_LABELS.get(label, label.lower())
        blurb = _LANDING_BLURBS.get(label, "")
        desc = _LANDING_DESCS.get(label, "")
        links.append(
            f'<a class="wheel-item" href="{href}">'
            f'<span class="landing-link">{icon}<span class="nav-label">{text}</span></span>'
            f'<span class="landing-copy">'
            f'<span class="landing-blurb">{blurb}</span>'
            f'<span class="landing-sub">{desc}</span>'
            f'</span>'
            f'</a>'
        )
    nav = '<div class="landing-wheel" id="landing-wheel">' + "".join(links) + "</div>"
    admin = '<a href="/login" class="landing-admin">admin</a>'
    page = bare.replace("</head>", _FONT_PRELOAD + _CHROME_LINK + _LANDING_LINK + "</head>", 1)
    return page.replace("</body>", _CRT_FX + nav + admin + _LANDING_SCRIPT + "</body>", 1)


@public.get("/", response_class=HTMLResponse)
async def root(request: Request):
    """Public landing page (non-admin sections). Logged-in admins skip it
    and land on /rd."""
    if request.cookies.get("session") == SESSION_TOKEN:
        return RedirectResponse(url="/rd", status_code=302)
    return _landing_html()


@public.get("/recruiter", response_class=HTMLResponse)
async def recruiter_page():
    """Public, auth-free résumé page for recruiters. Clean layout on the site
    palette (chrome.css), no bottom nav / cyber fx — built from the bare shell
    like the landing page."""
    _, bare = _index_pages()
    page = bare.replace("<title>wai-lau.net</title>",
                        "<title>Wai Lau — Senior Software Engineer</title>", 1)
    page = page.replace('<link rel="icon" type="image/svg+xml" href="/exec-skull.svg?v=1">\n'
                        '<link rel="icon" type="image/png" href="/favicon.png?v=3">',
                        _RECRUITER_FAVICON, 1)
    page = page.replace("</head>",
                        _RECRUITER_FONT_PRELOAD + _CHROME_LINK + _RECRUITER_LINK + "</head>", 1)
    body = _tmpl("recruiter.html") + '<script src="/recruiter.js?v=23"></script>'
    return page.replace("</body>", body + "</body>", 1)


@public.get("/login")
async def login_page(request: Request, next: str = ""):
    """Admin login screen. Already-authed visitors skip it and land on their
    redirect target (`?next=`) or `/rd`; everyone else gets the form."""
    if request.cookies.get("session") == SESSION_TOKEN:
        return RedirectResponse(url=_safe_local_path(next, "/rd"), status_code=302)
    # chrome.css (top of head, so its tokens still lose the cascade to the page's
    # own styles) + _APPLE_WEBAPP_META (manifest link, same as every other page)
    # injected directly -- this route reads the raw static file (needs the real
    # login form, which _index_pages() strips), so it can't reuse that helper.
    raw = _STATIC_INDEX.read_text().replace('<meta charset="UTF-8">', '<meta charset="UTF-8">' + _CHROME_LINK, 1)
    raw = raw.replace("</head>", _APPLE_WEBAPP_META + "</head>", 1)
    # The CRT stack, same as every other page. The layers are fixed,
    # pointer-events:none and painted at --z-modal, so they sit over the form
    # without taking a click off it.
    return HTMLResponse(raw.replace("</body>", _CRT_FX + "</body>", 1))


@public.post("/login")
async def login(request: Request):
    form = await request.form()
    key = form.get("key", "")
    if not same_secret(key, API_KEY):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid key")
    resp = RedirectResponse(url=_safe_local_path(form.get("next", ""), "/rd"), status_code=303)
    resp.set_cookie("session", SESSION_TOKEN, max_age=SESSION_MAX_AGE,
                    httponly=True, samesite="lax", secure=True)
    return resp


@public.get("/guest", response_class=HTMLResponse)
async def guest_login_page(next: str = "/mtg"):
    next_safe = _safe_next(next)
    _, bare = _index_pages()
    page = bare.replace("</head>", _FONT_PRELOAD + _CHROME_LINK + "</head>", 1)
    body_insert = _tmpl("guest_login.html").replace("{next}", html.escape(next_safe, quote=True)).replace("{site_key}", html.escape(TURNSTILE_SITE_KEY, quote=True))
    return page.replace("</body>", body_insert + _CRT_FX + "</body>", 1)


@public.post("/guest")
async def guest_login(request: Request):
    form = await request.form()
    token = form.get("cf-turnstile-response", "")
    next_path = _safe_next(form.get("next", "/mtg"))
    if not await verify_turnstile(token, request.headers.get("cf-connecting-ip")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Turnstile verification failed")
    resp = RedirectResponse(url=next_path, status_code=303)
    resp.set_cookie("guest_session", issue_guest_token(), max_age=SESSION_MAX_AGE,
                    httponly=True, samesite="lax", secure=True)
    return resp


@protected.post("/api/guest/token")
def api_guest_token(ttl: int = 86400):
    """Owner only: a guest token, for the test suites (they cannot solve a Turnstile
    challenge). Short-lived by default: one day, at most the cookie's 400."""
    return {"token": issue_guest_token(ttl=max(60, min(ttl, SESSION_MAX_AGE)))}


@public.get("/guest-login")
async def guest_login_alias(next: str = "/mtg"):
    """Bookmark-safe alias for the renamed /guest route."""
    return RedirectResponse(url=f"/guest?next={quote(_safe_next(next), safe='')}", status_code=302)


# ── pages ───────────────────────────────────────────────────────────────────


@protected.get("/hq", response_class=HTMLResponse)
async def hq_page():
    return _render_page("hq", _tmpl("hq.html"), full_height=True)


@protected.get("/debug", response_class=HTMLResponse)
async def debug_page():
    return _render_page("debug", _tmpl("debug.html"))


@guest_protected.get("/UI", response_class=HTMLResponse)
async def ui_page(request: Request):
    """Read-only palette + scale moodboard — renders chrome.css :root tokens.
    Guest-gated (Turnstile): exposes only the palette, no data. Admin cookie
    gets the full nav; everyone else the guest nav. (Route case-sensitive: `/UI`.)"""
    guest = request.cookies.get("session") != SESSION_TOKEN
    return _render_page("ui", _tmpl("ui.html"), guest=guest)


@public.get("/api/ui/usage")
def ui_usage():  # not async: it reads every template and script, so it runs in a thread
    """var(--X) occurrence counts + actually-used alphas per -hsl token +
    usage sites (per-(token, alpha) for -hsl colours; per-token under a flat
    "*" bucket for scale tokens), across templates + web assets, for the
    /UI moodboard. Definitions (`--x:`) don't match, so chrome.css only
    contributes its own genuine usages. Bare hsl(var(--X-hsl)) counts as
    alpha 1. Public: token names + derived site labels only."""
    paths = [
        *(f for d in app_paths.template_dirs() for f in d.glob("*.html")),
        *(f for d in app_paths.web_dirs() for ext in ("html", "css", "js") for f in d.glob(f"*.{ext}")),
        # all api modules — several ship inline CSS (security.py alone ~56 tokens)
        # that would otherwise misflag used tokens (e.g. --fs-2xl) as "unused" on
        # /UI. The count regex wants a literal `var(` so this file's own escaped
        # `var\(` regex source never self-matches.
        *(f for d in app_paths.py_dirs() for f in d.glob("*.py")),
    ]

    def site_label(text: str, idx: int, fname: str) -> str:
        """Best-effort 'where is this used' label: the nearest enclosing CSS
        selector, else the file name."""
        ob = text.rfind("{", 0, idx)
        if ob != -1 and idx - ob < 600:
            cut = max(text.rfind("}", 0, ob), text.rfind(";", 0, ob), text.rfind(">", 0, ob))
            sel = " ".join(text[cut + 1:ob].split())
            # reject JS/template-literal contexts (e.g. `${...}` grabs a bare $)
            if sel and len(sel) <= 50 and not any(c in sel for c in "()=`\"'$"):
                return sel
        return fname

    counts: dict[str, int] = {}
    alpha_tally: dict[str, dict[float, int]] = {}
    # token -> alpha-string -> {site label: count}
    sites: dict[str, dict[str, dict[str, int]]] = {}
    for p in paths:
        try:
            text = p.read_text()
        except OSError:
            continue
        if p.name == "chrome.css":
            # drop the :root definition block — its usage-hint comments
            # would inflate counts
            text = re.sub(r":root\s*\{[^}]*\}", "", text)
        for m in re.finditer(r"var\(--([\w-]+)", text):
            name = m.group(1)
            counts[name] = counts.get(name, 0) + 1
            # non-hsl (scale) tokens: record usage sites under a flat "*" bucket
            # so /UI can list WHERE each scale token is used, like the colour
            # tables. -hsl tokens get their alpha-keyed sites in the loop below.
            if not name.endswith("-hsl"):
                label = site_label(text, m.start(), p.name)
                bucket = sites.setdefault(name, {}).setdefault("*", {})
                bucket[label] = bucket.get(label, 0) + 1
        for m in re.finditer(r"var\(--([\w-]+-hsl)\)(?:\s*/\s*([\d.]+))?", text):
            name = m.group(1)
            a = float(m.group(2)) if m.group(2) else 1.0
            tally = alpha_tally.setdefault(name, {})
            tally[a] = tally.get(a, 0) + 1
            key = f"{a:g}"
            label = site_label(text, m.start(), p.name)
            bucket = sites.setdefault(name, {}).setdefault(key, {})
            bucket[label] = bucket.get(label, 0) + 1
    # per-token: sorted alpha steps + a parallel list of their usage counts
    alphas = {k: sorted(v) for k, v in alpha_tally.items()}
    alpha_counts = {k: [alpha_tally[k][a] for a in steps] for k, steps in alphas.items()}
    return {"counts": counts, "alphas": alphas, "alpha_counts": alpha_counts, "sites": sites}


@protected.get("/rd", response_class=HTMLResponse)
async def rd_page():
    return _render_page("rd", _tmpl("rd.html"), full_height=True)


@guest_protected.get("/security", response_class=HTMLResponse)
async def security_page(request: Request):
    # Guest-gated (Turnstile). Rendered from data/security.json, refreshed out-of-band
    # by the host cron (scripts/security/refresh.py, reads /var/log as root); carries
    # NO owner-identifying data. Non-owners get the guest nav.
    guest = request.cookies.get("session") != SESSION_TOKEN
    return _render_page("security", render_security(load_security_data()), guest=guest)


@guest_protected.get("/mtg", response_class=HTMLResponse)
async def mtg_page(request: Request):
    is_full_auth = request.cookies.get("session") == SESSION_TOKEN
    return _render_page("mtg", _tmpl("mtg.html"), guest=not is_full_auth)


@guest_protected.get("/tarot", response_class=HTMLResponse)
async def tarot_page(request: Request):
    is_full_auth = request.cookies.get("session") == SESSION_TOKEN
    return _render_page("tarot", _tmpl("tarot.html"), guest=not is_full_auth)


@guest_protected.get("/nightfall", response_class=HTMLResponse)
async def nightfall_page(request: Request):
    is_full_auth = request.cookies.get("session") == SESSION_TOKEN
    page = build_nightfall_html()
    _nf_style = "<style>body,.App{background:#000!important;background-color:#000!important}html,body{height:100%!important;overflow:hidden!important}#root{height:calc(100% - var(--nav-h,0px))!important}.container{--v-pct:calc((100vh - var(--nav-h,0px) - env(safe-area-inset-top,2em)*2)/100*1.5)!important}</style>"
    page = page.replace("</head>", _CHROME_LINK + _nf_style + "</head>", 1)
    _nf_script = (
        "<script>"
        # Prevent Escape from exiting native fullscreen — game handles Escape itself
        "document.addEventListener('keydown',function(e){if(e.key==='Escape'&&_waiFs)e.preventDefault();},true);"
        # Sync _waiFs state if fullscreen exits via browser UI (not Escape)
        "document.addEventListener('fullscreenchange',function(){"
        "if(!document.fullscreenElement&&_waiFs){_waiFs=false;document.body.classList.remove('wai-fs');"
        "var btn=document.getElementById('wai-fs-btn');if(btn)btn.textContent='⛶';_clearFsLayout();}});"
        "</script>"
    )
    page = page.replace("</body>", _build_nav("nightfall", guest=not is_full_auth) + _nf_script + "</body>", 1)
    resp = HTMLResponse(page)
    # Mint the guest's save id HERE rather than lazily in the API. wai-save-sync.js
    # fires its three slot POSTs in parallel the moment the page loads, and a
    # cookie-less gamesave request mints its own id -- three simultaneous ones
    # would scatter a single guest's slots across three buckets. Stamping it on
    # the page guarantees the cookie exists before any /api/gamesave call runs.
    gid, minted = save_identity(request)
    if minted:
        set_guest_cookie(resp, gid)
    return resp


# ── read-only view data ─────────────────────────────────────────────────────


@protected.get("/api/debug/logs")
def api_debug_logs():
    from helpers import _RD_LOG as _log_path

    def entries(p: Path) -> list:
        # A truncated/corrupted log (interrupted write, non-atomic writer) must
        # not 500 the whole viewer -- skip that one file, like api_tarot_readings.
        try:
            return json.loads(p.read_text())
        except (json.JSONDecodeError, OSError):
            return []

    files = [{"name": "today", "entries": entries(_log_path) if _log_path.exists() else []}]
    # archived logs, newest first
    for path in sorted(glob.glob(str(DATA_DIR / "activity_log_[0-9]*.json")), reverse=True):
        files.append({"name": Path(path).stem.replace("activity_log_", ""), "entries": entries(Path(path))})
    return {"files": files}


@protected.get("/api/debug/cron")
def api_debug_cron():
    """Every cron job's output, one file per day per job.

    The writers are different uids -- the morning pipeline as root inside the
    container (in data/cron), graphify as the deploy user and the security
    refresh and cc probe as host root (in the read-only host log dirs,
    helpers.cron_log_dirs) -- so each writes its OWN file
    (`YYYY-MM-DD__job.log`) rather than sharing a daily one, which the first
    writer would otherwise own and lock the others out of.

    The tail is what matters when something failed overnight, so an oversized
    file is cut from the FRONT; a corrupt or unreadable one is skipped rather
    than 500ing the viewer, like the activity-log reader above.
    """
    cap = 20000
    days: dict[str, list] = {}
    from helpers import cron_log_dirs
    paths = [p for d in cron_log_dirs() for p in glob.glob(str(d / "*.log"))]
    for path in sorted(paths, key=lambda s: Path(s).name, reverse=True):
        p = Path(path)
        day, _, job = p.stem.partition("__")
        try:
            text = p.read_text(errors="replace")
        except OSError:
            continue
        clipped = len(text) > cap
        days.setdefault(day, []).append({
            "job": job or "cron",
            "bytes": p.stat().st_size,
            "text": ("… earlier output trimmed …\n" + text[-cap:]) if clipped else text,
        })
    return {"days": [{"day": d, "jobs": days[d]} for d in sorted(days, reverse=True)]}


@protected.get("/api/tarot/readings")
def api_tarot_readings():
    p = DATA_DIR / "tarot_readings.json"
    if not p.exists():
        return {"readings": []}
    try:
        readings = json.loads(p.read_text())
        if not isinstance(readings, list):
            readings = []
    except json.JSONDecodeError:
        readings = []
    return {"readings": readings}


@protected.get("/api/mtg/log")
def api_mtg_log():
    """Every MTG session transcript, for the owner-only /debug viewer.

    Owner-only (`protected`, NOT the guest mtg_router): the store is shared
    across auth tiers and holds Wai's own /mtg chats, and it returns ALL
    sessions with no per-caller scoping — a guest must never read it. Mirrors
    /api/tarot/readings. Route intentionally lives here, not in mtg/routes.py."""
    sessions_dir = DATA_DIR / "mtg_sessions"
    if not sessions_dir.exists():
        return {"sessions": []}
    sessions = []
    for path in sorted(sessions_dir.glob("*.json"), reverse=True):
        try:
            sessions.append(json.loads(path.read_text()))
        except Exception:
            pass
    return {"sessions": sessions}


# ── data file serving ───────────────────────────────────────────────────────


# Never served, even to the owner: noodle's directory holds the secret that
# mints draft tokens and every sealed poll (security audit 2026-10-14 -- an
# XSS or a bad script on an owner page could have fetched secret.key here).
_DATA_NEVER = ("noodle",)


@protected.get("/data/{filename:path}")
async def serve_data(filename: str):
    base = DATA_DIR.resolve()
    path = (DATA_DIR / filename).resolve()
    if not path.is_relative_to(base):   # not a string prefix: /app/data2 is not inside
        raise HTTPException(status_code=400, detail="Invalid path")
    rel = path.relative_to(base).parts
    if rel and rel[0] in _DATA_NEVER:
        raise HTTPException(status_code=404)
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(str(path))
