"""Errors in a visitor's browser, reported by the page itself (owner decision, 2026-12-27).

web/page-report.js runs on every page and sends one small report when a script fails, a page
never finishes opening or a chat reply never starts. Anyone can send one, so nothing a sender
writes is kept: each field must be on a list here, a plain number, or the name of a file this
site serves, and a report with anything else in it is refused whole.

Kept in data/page_errors.json: a count per error, at most MAX_ERRORS of them, for KEEP_S. The
sender's address is used for the hourly limit and never stored.

The first report of an error in a file's current version sends one line to the owner's monitoring
(phone_push.send), which wakes the Claude chat of this repo. ARCHITECTURE.md section 20n.
"""
import asyncio
import json
import re
import threading
import time
from pathlib import Path

from fastapi import HTTPException, Request, Response

import asset_version
import phone_push
from auth import rate_exempt
from helpers import DATA_DIR
from rate_limit import GuestHour, RateLimit
from routers import protected, public

PAGES = frozenset({
    "/", "/UI", "/debug", "/emet", "/exec", "/graph", "/guest", "/hosaka", "/hq", "/login", "/mtg",
    "/nightfall", "/noodle", "/noodle-tc", "/printer", "/privacy", "/rd", "/recruiter",
    "/security", "/spire", "/tarot", "/yt-dlp", "/zombo"})
SCRIPT_KINDS = frozenset({
    "Error", "TypeError", "ReferenceError", "SyntaxError", "RangeError", "URIError", "EvalError",
    "AggregateError", "InternalError", "DOMException"})
PAGE_KINDS = {"PageStuck": "page never finished opening", "ReplyStuck": "reply never started"}
BROWSERS = (("Edge", r"Edg(?:e|A|iOS)?/(\d+)"), ("Samsung Internet", r"SamsungBrowser/(\d+)"),
            ("Opera", r"OPR/(\d+)"), ("Firefox", r"(?:Firefox|FxiOS)/(\d+)"),
            ("Chrome", r"(?:Chrome|CriOS)/(\d+)"), ("Safari", r"Version/(\d+)[\d.]* .*Safari/"),
            # a home-screen page on an iPhone names no browser, only the system
            ("Safari", r"(?:iPhone|CPU) OS (\d+)[\d_]* like Mac OS X"))
_FILE = re.compile(r"/[\w./-]{1,90}\.(?:js|mjs)")
_VERSION = re.compile(r"[0-9a-f]{8,10}")
FIELDS = {"page", "kind", "file", "line", "v"}

MAX_BYTES = 1024
MAX_ERRORS = 500
KEEP_S = 30 * 86400
QUIET_S = 86400         # one error wakes the chat at most once in this long
WAKES_A_DAY = 3
WAKE = True             # monitoring hands the line to scripts/page-error-kick (its fixer/pages.py)
NIGHTFALL_DIR = Path("/app/nightfall")

per_address = RateLimit(max_reqs=10, window_s=3600)
everyone = GuestHour(200)
_lock = threading.Lock()


def _path() -> Path:
    return DATA_DIR / "page_errors.json"


def current_version(file: str) -> str | None:
    """The version of `file` a page loads now, or None when this site serves no such file."""
    if ".." in file.split("/"):
        return None
    if file.startswith("/nightfall-game/static/"):     # its pages stamp the file's time
        f = NIGHTFALL_DIR / file.removeprefix("/nightfall-game/")
        return str(int(f.stat().st_mtime)) if f.is_file() else None
    return asset_version.version(file)


def browser(user_agent: str) -> str:
    for name, pattern in BROWSERS:
        m = re.search(pattern, user_agent[:400])
        if m:
            return f"{name} {int(m[1][:3])}"
    return "another browser"


def checked(body: bytes) -> dict | None:
    """The report as five safe values, or None when any part of it is not on the lists."""
    try:
        r = json.loads(body)
    except ValueError:
        return None
    if not isinstance(r, dict) or not set(r) <= FIELDS:
        return None
    page, kind, file, line, v = (r.get(k) for k in ("page", "kind", "file", "line", "v"))
    if not (isinstance(page, str) and page in PAGES and isinstance(kind, str)):
        return None
    if kind in PAGE_KINDS:
        return {"page": page, "kind": kind} if set(r) == {"page", "kind"} else None
    if (kind not in SCRIPT_KINDS or not isinstance(file, str) or not _FILE.fullmatch(file)
            or type(line) is not int or not 0 <= line < 1_000_000
            or not isinstance(v, str) or not _VERSION.fullmatch(v)
            or current_version(file) is None):
        return None
    return {"page": page, "kind": kind, "file": file, "line": line, "v": v}


def _same(a: dict, b: dict) -> bool:
    """One error, wherever it shows: the page counts only when no file is named."""
    keys = ("kind", "file", "line", "v") if "file" in a else ("kind", "page")
    return all(a.get(k) == b.get(k) for k in keys)


def _load() -> dict:
    try:
        data = json.loads(_path().read_text())
        return {"errors": list(data["errors"]), "wakes": list(data["wakes"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"errors": [], "wakes": []}


def _due(report: dict, data: dict, now: float) -> bool:
    """Whether this report wakes the chat: a file's current version, quiet for a day, 3 a day."""
    if "file" in report and report["v"] != current_version(report["file"]):
        return False            # an open tab still runs an old file: counted only
    if len(data["wakes"]) >= WAKES_A_DAY:
        return False
    return not any(_same(e, report) and now - e.get("woke", 0) < QUIET_S for e in data["errors"])


def record(report: dict, agent: str, now: float) -> str | None:
    """Count one checked report. Returns the line for monitoring when it is time for one."""
    with _lock:
        data = _load()
        errors = [e for e in data["errors"] if now - e["last"] < KEEP_S]
        data["wakes"] = [t for t in data["wakes"] if now - t < 86400]
        entry = next((e for e in errors if e["page"] == report["page"] and _same(e, report)), None)
        if entry is None:
            entry = {**report, "count": 0, "first": int(now), "browsers": {}}
            errors.append(entry)
        entry["count"] += 1
        entry["last"] = int(now)
        name = browser(agent)
        entry["browsers"][name] = entry["browsers"].get(name, 0) + 1
        data["errors"] = sorted(errors, key=lambda e: e["last"])[-MAX_ERRORS:]
        wake = WAKE and _due(report, data, now)
        if wake:
            entry["woke"] = int(now)
            data["wakes"].append(int(now))
        tmp = _path().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(_path())
    return line_for(entry, name) if wake else None


def line_for(e: dict, name: str) -> str:
    where = f", page {e['page']}, {name}"
    if "file" in e:
        return f"{e['kind']} in {e['file']} line {e['line']} (version {e['v']}){where}"
    return PAGE_KINDS[e['kind']] + where


async def _small_body(request: Request) -> bytes:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BYTES:
            raise HTTPException(413, "Too long.")
    return body


@public.post("/api/page-error", status_code=204)
async def api_page_error(request: Request):
    """A page's report about itself. Tests (rate_exempt) are checked but never counted."""
    test = rate_exempt(request)
    if not test:
        per_address.check(request)
        everyone.take()
    report = checked(await _small_body(request))
    if report is None:
        raise HTTPException(400, "Not a report this site takes.")
    if not test:
        line = await asyncio.to_thread(
            record, report, request.headers.get("user-agent", ""), time.time())
        if line:
            await phone_push.send("intake", line, title="exec-fn page error", tags="to-errors")
    return Response(status_code=204)


@protected.get("/api/page-errors")
def api_page_errors():
    """What the pages have reported, newest first."""
    return {"errors": sorted(_load()["errors"], key=lambda e: -e["last"])}
