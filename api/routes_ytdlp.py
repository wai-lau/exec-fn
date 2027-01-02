"""/yt-dlp: paste a YouTube link, save the video's sound as YouTube has it.

YouTube refuses this server's address, so the home server downloads (yt-box/, reached like the
other home services through a reverse tunnel). A link never leaves here as typed: only the
video's 11-character id does. Nothing is stored here; a finished file is passed straight on.

Guests may use it (owner decision, 2027-01-01), within limits; the owner has none. A guest is
known to the home server only as a keyed hash, and sees only what the same hash asked for.
ARCHITECTURE.md §20o.
"""
import hashlib
import hmac
import os
import re
import time
from urllib.parse import parse_qs, quote, urlsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

from auth import API_KEY, is_owner
from pages import _render_page, _tmpl
from rate_limit import RateLimit, client_ip
from routers import guest_protected, protected
from small_stores import editing

HOME = os.environ.get("YT_BOX_UPSTREAM", "172.17.0.1:8133")
GUEST_A_DAY = 5
GUESTS_A_DAY = 30
EMPTY = {"guests_open": True, "day": "", "total": 0, "by": {}}
FORMS = ("best", "m4a")
TYPES = {"opus": "audio/ogg", "ogg": "audio/ogg", "m4a": "audio/mp4", "mp3": "audio/mpeg"}

_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_JOB = re.compile(r"[A-Za-z0-9_-]{22}")
_ask_often = RateLimit(max_reqs=20, window_s=60)
_look_often = RateLimit(max_reqs=180, window_s=60)   # the page looks once a second

SAY = {
    "link": "That is not a link to a YouTube video.",
    "playlist": "That is a playlist. Paste the link of one video.",
    "away": "The computer at home that does the downloading can't be reached. Try again later.",
    "closed": "Closed for guests right now.",
    "mine": f"You have had your {GUEST_A_DAY} downloads for today. More after midnight.",
    "day": "Guests have used up today's downloads. More after midnight.",
    "busy": "Your last one is still going. One at a time.",
    "full": "Too many people are waiting. Try again in a few minutes.",
    "disk": "The disk at home is too full for this one.",
    "live": "Live streams don't work, only finished videos.",
    "long": "That video is too long. Guests can get up to 20 minutes.",
    "big": "That file is too big for guests.",
    "slow": "YouTube was too slow, so the download was stopped. Try again.",
    "age": "YouTube wants a sign-in for this video, so it can't be downloaded.",
    "form": "YouTube has no sound in that format for this video. Try the other one.",
    "unavailable": "YouTube says this video isn't available.",
    "refused": "YouTube is turning the computer at home away right now.",
    "gone": "That file is gone. Files are kept for half an hour.",
    "failed": "The download failed. Try again.",
}


def video_id(text: str) -> str:
    """The id in a link to one YouTube video; ValueError("link" or "playlist") without one."""
    text = text.strip()
    try:
        url = urlsplit(text if "://" in text else "https://" + text)
        host = (url.hostname or "").lower()
    except ValueError:
        raise ValueError("link") from None
    if url.scheme not in ("http", "https") or host not in _HOSTS:
        raise ValueError("link")
    parts = [p for p in url.path.split("/") if p]
    query = parse_qs(url.query)
    if host == "youtu.be":
        found = parts[0] if parts else ""
    elif parts[:1] == ["watch"]:
        found = query.get("v", [""])[0]
    elif len(parts) > 1 and parts[0] in ("shorts", "embed", "live", "v"):
        found = parts[1]
    else:
        found = ""
    if not _ID.fullmatch(found):
        raise ValueError("playlist" if "list" in query and not found else "link")
    return found


def _keyed(text: str) -> str:
    return hmac.new(API_KEY.encode(), f"yt-dlp:{text}".encode(), hashlib.sha256).hexdigest()[:32]


def _who(request: Request) -> str:
    return "owner" if is_owner(request) else _keyed(request.cookies.get("guest_session", ""))


def _today(data: dict) -> dict:
    day = time.strftime("%Y-%m-%d")
    if data["day"] != day:      # yesterday's hashes go with yesterday's counts
        data.update(day=day, total=0, by={})
    return data


def _keys(request: Request) -> tuple[str, str]:
    """What a guest's count hangs on: the guest login and the address, so a new login is no new
    allowance. The address is hashed with the day, so the same one looks different tomorrow."""
    return _who(request), _keyed(f"{time.strftime('%Y-%m-%d')} {client_ip(request)}")


def _left(data: dict, keys: tuple[str, str]) -> int:
    used = max(data["by"].get(k, 0) for k in keys)
    return max(0, min(GUEST_A_DAY - used, GUESTS_A_DAY - data["total"]))


def _take(keys: tuple[str, str]) -> None:
    with editing("yt_dlp", dict(EMPTY, by={})) as data:
        _today(data)
        if not data["guests_open"]:
            raise _no("closed", 403)
        if data["total"] >= GUESTS_A_DAY:
            raise _no("day", 429)
        if not _left(data, keys):
            raise _no("mine", 429)
        _count(data, keys, 1)


def _give_back(keys: tuple[str, str]) -> None:
    with editing("yt_dlp", dict(EMPTY, by={})) as data:
        if _today(data)["total"]:
            _count(data, keys, -1)


def _count(data: dict, keys: tuple[str, str], n: int) -> None:
    data["total"] += n
    for k in keys:
        data["by"][k] = max(0, data["by"].get(k, 0) + n)


def _guests_open() -> bool:
    with editing("yt_dlp", dict(EMPTY, by={})) as data:
        return data["guests_open"]


def _no(word: str, status: int) -> HTTPException:
    return HTTPException(status, {"error": word, "message": SAY.get(word, SAY["failed"])})


async def _home(method: str, path: str, **kw) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8, connect=4)) as client:
            return await client.request(method, f"http://{HOME}{path}", **kw)
    except httpx.HTTPError:
        raise _no("away", 503) from None


def _check_guest(request: Request) -> None:
    """Every look reaches the home server, so a guest's are counted too. The switch also covers a
    download that is under way."""
    if is_owner(request):
        return
    _look_often.check(request)
    if not _guests_open():
        raise _no("closed", 403)


@guest_protected.get("/yt-dlp", response_class=HTMLResponse)
async def ytdlp_page(request: Request):
    html, guest = _tmpl("ytdlp.html"), not is_owner(request)
    if guest:
        html = re.sub(r"<!-- owner -->.*?<!-- /owner -->", "", html, flags=re.DOTALL)
    return _render_page("yt-dlp", html, full_height=True, guest=guest)


@guest_protected.get("/api/yt-dlp/state")
async def ytdlp_state(request: Request):
    """Can this visitor download now, and if not, why not."""
    owner, keys = is_owner(request), _keys(request)
    if not owner:
        _look_often.check(request)
    try:
        home = (await _home("GET", "/health")).json()
    except HTTPException:
        home = {"ok": False}
    with editing("yt_dlp", dict(EMPTY, by={})) as data:
        left = _left(_today(data), keys)
        is_open, total = data["guests_open"] and home.get("guests_open", True), data["total"]
    why = "" if home["ok"] else "away"
    if not owner and not why:
        why = ("closed" if not is_open else "day" if total >= GUESTS_A_DAY
               else "" if left else "mine")
    out = {"ok": not why, "message": SAY[why] if why else ""}
    if owner:
        refused = home.get("closed_by") == "refused"
        out["guests"] = {"open": is_open, "today": total, "refused": refused}
    else:
        out["left"] = left
    return JSONResponse(out)


@guest_protected.post("/api/yt-dlp/jobs")
async def ytdlp_start(request: Request):
    owner = is_owner(request)
    if not owner:
        _ask_often.check(request)
    try:
        body = await request.json()
        form, link = body["form"], body["link"]
        if form not in FORMS or not isinstance(link, str) or len(link) > 2000:
            raise ValueError("link")
        video = video_id(link)
    except (ValueError, KeyError, TypeError) as e:
        raise _no("playlist" if str(e) == "playlist" else "link", 400) from None
    keys = _keys(request)
    if not owner:
        _take(keys)
    try:
        r = await _home("POST", "/jobs", json={"who": keys[0], "video": video, "form": form})
        if r.status_code != 200:
            word = r.json().get("error", "failed")
            raise _no(word, 403 if word == "closed" else 409)
    except HTTPException:
        if not owner:
            _give_back(keys)
        raise
    return JSONResponse(_shown(r.json()))


def _shown(job: dict) -> dict:
    if job["error"]:
        job["message"] = SAY.get(job["error"], SAY["failed"])
    return job


def _job_path(job: str) -> str:
    if not _JOB.fullmatch(job):
        raise _no("gone", 404)
    return f"/jobs/{job}"


@guest_protected.get("/api/yt-dlp/jobs/{job}")
async def ytdlp_job(job: str, request: Request):
    _check_guest(request)
    r = await _home("GET", _job_path(job), headers={"X-Who": _who(request)})
    if r.status_code != 200:
        raise _no("gone", 404)
    return JSONResponse(_shown(r.json()))


def _file_name(title: str, ext: str) -> str:
    """A Content-Disposition for the video's title, without what a file system refuses."""
    name = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]+', " ", title)
    name = re.sub(r"\s+", " ", name).strip(" .")[:150] or "youtube"
    plain = name.encode("ascii", "ignore").decode().strip() or "youtube"
    return (f'attachment; filename="{plain}.{ext}"; '
            f"filename*=UTF-8''{quote(f'{name}.{ext}', safe='')}")


@guest_protected.get("/api/yt-dlp/jobs/{job}/file")
async def ytdlp_file(job: str, request: Request):
    _check_guest(request)
    path, headers = _job_path(job), {"X-Who": _who(request)}
    about = await _home("GET", path, headers=headers)
    if about.status_code != 200 or about.json()["state"] != "ready":
        raise _no("gone", 404)
    info = about.json()
    client = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=4))
    try:
        r = await client.send(client.build_request("GET", f"http://{HOME}{path}/file",
                                                   headers=headers), stream=True)
    except httpx.HTTPError:
        await client.aclose()
        raise _no("away", 503) from None
    if r.status_code != 200:
        await r.aclose()
        await client.aclose()
        raise _no("busy", 409) if r.status_code == 409 else _no("gone", 404)

    async def body():
        try:
            async for chunk in r.aiter_raw():
                yield chunk
        finally:
            await r.aclose()
            await client.aclose()

    return StreamingResponse(body(), media_type=TYPES.get(info["ext"], "application/octet-stream"),
                             headers={"Content-Length": r.headers["content-length"],
                                      "Content-Disposition": _file_name(info["title"], info["ext"]),
                                      "Cache-Control": "private, no-store",
                                      "X-Accel-Buffering": "no"})


@protected.post("/api/yt-dlp/guests")
async def ytdlp_guests(request: Request):
    """The owner's switch for guests. Closing counts at once, also with home out of reach; opening
    asks home first, which may have closed by itself because YouTube turned it away."""
    is_open = (await request.json()).get("open")
    if not isinstance(is_open, bool):
        raise HTTPException(400, "open must be true or false")
    if is_open:
        await _home("POST", "/guests", json={"open": True})
    with editing("yt_dlp", dict(EMPTY, by={})) as data:
        data["guests_open"] = is_open
    if not is_open:
        try:
            await _home("POST", "/guests", json={"open": False})
        except HTTPException:
            pass
    return JSONResponse({"open": is_open})
