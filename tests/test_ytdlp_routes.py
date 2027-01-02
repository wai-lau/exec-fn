"""The site's half of /yt-dlp (api/routes_ytdlp.py): who may ask, how often, and for whose file.

Behind it runs the real home service with a made-up yt-dlp (fake_ytbox.py), so the two halves are
tested as they meet. No test reaches YouTube or the home server."""
import os
import re
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _name in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_name, "test")
import auth  # noqa: E402
import helpers  # noqa: E402
import rate_limit  # noqa: E402
import routes_ytdlp as yt  # noqa: E402
import small_stores  # noqa: E402
from fake_ytbox import Home  # noqa: E402

LINK = "https://www.youtube.com/watch?v=abcDEF_-123"
OWNER = {"cookie": f"session={auth.SESSION_TOKEN}"}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "GUEST_STORE", tmp_path / "guests.json")
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(yt, "_ask_often", rate_limit.RateLimit(max_reqs=20, window_s=60))
    monkeypatch.setattr(yt, "_look_often", rate_limit.RateLimit(max_reqs=180, window_s=60))
    (tmp_path / "home").mkdir()
    h = Home(tmp_path / "home")
    monkeypatch.setattr(yt, "HOME", h.address)
    yield h
    h.stop()


@pytest.fixture
def site(home):
    app = FastAPI()
    app.include_router(yt.guest_protected)
    app.include_router(yt.protected)
    return TestClient(app)


def guest(ip="203.0.113.1"):
    return {"cookie": f"guest_session={auth.issue_guest_token()}", "x-real-ip": ip}


def ask(site, who, link=LINK, form="best"):
    return site.post("/api/yt-dlp/jobs", json={"link": link, "form": form}, headers=who)


def wait(site, job, who):
    for _ in range(200):
        r = site.get(f"/api/yt-dlp/jobs/{job}", headers=who)
        if r.status_code != 200 or r.json()["state"] in ("ready", "failed"):
            return r
        time.sleep(0.03)
    raise AssertionError(r.json())


def why(r) -> str:
    return r.json()["detail"]["error"]


def state(site, who) -> dict:
    return site.get("/api/yt-dlp/state", headers=who).json()


# ── links ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("link", [
    LINK, "youtu.be/abcDEF_-123?si=x", "https://youtu.be/abcDEF_-123",
    " " + LINK + "&list=PL1&t=3 ", "https://m.youtube.com/watch?app=desktop&v=abcDEF_-123",
    "www.youtube.com/shorts/abcDEF_-123", "https://music.youtube.com/watch?v=abcDEF_-123&list=RD",
    "https://youtube.com/live/abcDEF_-123", "https://www.youtube.com/embed/abcDEF_-123"])
def test_a_link_to_one_video_gives_its_id(link):
    assert yt.video_id(link) == "abcDEF_-123"


@pytest.mark.parametrize("link", [
    "", "hello", "abcDEF_-123", "https://vimeo.com/1",
    "https://youtube.com.evil.net/watch?v=abcDEF_-123",
    "https://evil.net/?u=https://youtu.be/abcDEF_-123", "http://192.168.2.1/watch?v=abcDEF_-123",
    "https://youtube.com@192.168.2.1/watch?v=abcDEF_-123", "file:///etc/passwd",
    "ftp://youtu.be/abcDEF_-123", "https://youtu.be/--exec",
    "https://www.youtube.com/watch?v=abcDEF_-123x", "https://www.youtube.com/@a",
    "https://[youtu.be/abcDEF_-123", "https://youtu.be/abcDEF_-12%0a"])
def test_anything_else_is_no_video_link(link):
    with pytest.raises(ValueError, match="link"):
        yt.video_id(link)


def test_a_playlist_is_named_as_one(site, home):
    r = ask(site, OWNER, "https://www.youtube.com/playlist?list=PLabc")
    assert (r.status_code, why(r)) == (400, "playlist")
    assert home.calls() == []


@pytest.mark.parametrize("body", [
    None, [], {}, {"link": 5, "form": "best"}, {"link": LINK}, {"link": LINK, "form": "mp3"},
    {"link": "x" * 3000, "form": "best"}])
def test_an_odd_request_is_refused(site, home, body):
    assert site.post("/api/yt-dlp/jobs", json=body, headers=OWNER).status_code == 400


# ── who gets in ───────────────────────────────────────────────────────────────
def test_without_a_login_nothing_answers(site):
    job = "/api/yt-dlp/jobs/" + "a" * 22
    for path in ("/yt-dlp", "/api/yt-dlp/state", job, job + "/file"):
        assert site.get(path).status_code == 401
    assert ask(site, {}).status_code == 401
    assert site.post("/api/yt-dlp/guests", json={"open": True}).status_code == 401


def test_the_switch_is_the_owners(site):
    assert site.post("/api/yt-dlp/guests", json={"open": True}, headers=guest()).status_code == 401
    assert site.post("/api/yt-dlp/guests", json={"open": "yes"}, headers=OWNER).status_code == 400


def test_a_guest_gets_the_file_with_its_title(site, home):
    home.plan(info={"title": 'Caf\u00e9 / "live": part\u202e 1'})
    ann = guest()
    job = ask(site, ann).json()["job"]
    assert wait(site, job, ann).json()["state"] == "ready"
    r = site.get(f"/api/yt-dlp/jobs/{job}/file", headers=ann)
    assert r.content == b"s" * 1000 and r.headers["content-length"] == "1000"
    assert r.headers["content-type"] == "audio/ogg"
    assert r.headers["content-disposition"] == (
        'attachment; filename="Caf live part 1.opus"; '
        "filename*=UTF-8''Caf%C3%A9%20live%20part%201.opus")
    assert "no-store" in r.headers["cache-control"]


def test_a_guest_never_sees_anothers_file(site, home):
    ann, ben = guest(), guest("203.0.113.2")
    job = ask(site, ann).json()["job"]
    wait(site, job, ann)
    for who in (ben, OWNER):
        assert site.get(f"/api/yt-dlp/jobs/{job}", headers=who).status_code == 404
        assert site.get(f"/api/yt-dlp/jobs/{job}/file", headers=who).status_code == 404
    assert site.get("/api/yt-dlp/jobs/..%2f..%2fhealth", headers=ann).status_code == 404


# ── how often ─────────────────────────────────────────────────────────────────
def spend(site, n, who):
    for _ in range(n):
        r = ask(site, who)
        assert r.status_code == 200, r.json()
        wait(site, r.json()["job"], who)


def test_a_guest_gets_five_a_day_and_a_new_login_gives_no_more(site, home):
    ann = guest()
    assert state(site, ann)["left"] == 5
    spend(site, 5, ann)
    assert why(ask(site, ann)) == why(ask(site, guest())) == "mine"          # same address
    assert why(ask(site, {**ann, "x-real-ip": "203.0.113.9"})) == "mine"     # same login
    assert state(site, ann) == {"ok": False, "left": 0, "message": yt.SAY["mine"]}
    assert ask(site, guest("203.0.113.2")).status_code == 200


def test_all_guests_share_thirty_a_day_and_the_owner_none_of_it(site, home, monkeypatch):
    monkeypatch.setattr(yt, "GUESTS_A_DAY", 2)
    spend(site, 1, guest("203.0.113.1"))
    spend(site, 1, guest("203.0.113.2"))
    late = guest("203.0.113.3")
    assert why(ask(site, late)) == "day"
    assert state(site, late)["message"] == yt.SAY["day"]
    spend(site, 7, OWNER)
    assert state(site, OWNER) == {"ok": True, "message": "",
                                  "guests": {"open": True, "today": 2, "refused": False}}


def test_the_counts_start_again_at_midnight_and_forget_who(site, home, monkeypatch):
    spend(site, 1, guest())
    monkeypatch.setattr(yt.time, "strftime", lambda _: "2099-01-01")
    assert state(site, guest())["left"] == 5
    with small_stores.editing("yt_dlp", {}) as data:
        assert (data["total"], data["by"]) == (0, {})


def test_what_is_kept_about_a_guest_is_a_hash(site, home, tmp_path):
    ann = guest("203.0.113.77")
    spend(site, 1, ann)
    for kept in (tmp_path / "yt_dlp.json", home.folder / "state" / "state.json"):
        text = kept.read_text()
        assert "203.0.113.77" not in text and ann["cookie"].split("=")[1] not in text
        assert "abcDEF_-123" not in text


def test_a_download_that_never_started_does_not_count(site, home, monkeypatch):
    ann = guest()
    monkeypatch.setattr(yt, "HOME", "127.0.0.1:1")
    r = ask(site, ann)
    assert (r.status_code, why(r)) == (503, "away")
    assert state(site, ann) == {"ok": False, "left": 5, "message": yt.SAY["away"]}


def test_asking_too_fast_is_stopped_for_guests_only(site, home):
    codes = {ask(site, guest(), "nonsense").status_code for _ in range(25)}
    assert codes == {400, 429}
    assert {ask(site, OWNER, "nonsense").status_code for _ in range(25)} == {400}


def test_a_guest_cannot_flood_the_home_server_with_looks(site, home, monkeypatch):
    monkeypatch.setattr(yt, "_look_often", rate_limit.RateLimit(max_reqs=3, window_s=60))
    ann, job = guest(), "a" * 22
    paths = ("/api/yt-dlp/state", f"/api/yt-dlp/jobs/{job}", f"/api/yt-dlp/jobs/{job}/file")
    assert [site.get(p, headers=ann).status_code for p in paths] == [200, 404, 404]
    assert {site.get(p, headers=ann).status_code for p in paths} == {429}
    assert {site.get(p, headers=OWNER).status_code for p in paths * 2} == {200, 404}


def test_a_file_is_fetched_twice_at_once_at_most(site, home):
    ann = guest()
    job = ask(site, ann).json()["job"]
    wait(site, job, ann)
    home.box.jobs[job].fetching = 2
    r = site.get(f"/api/yt-dlp/jobs/{job}/file", headers=ann)
    assert (r.status_code, why(r)) == (409, "busy")
    home.box.jobs[job].fetching = 1
    assert site.get(f"/api/yt-dlp/jobs/{job}/file", headers=ann).status_code == 200


# ── the switch ────────────────────────────────────────────────────────────────
def switch(site, is_open):
    return site.post("/api/yt-dlp/guests", json={"open": is_open}, headers=OWNER)


def test_closing_stops_guests_at_once_and_not_the_owner(site, home):
    ann = guest()
    job = ask(site, ann).json()["job"]
    wait(site, job, ann)
    assert switch(site, False).json() == {"open": False}
    for path in (f"/api/yt-dlp/jobs/{job}", f"/api/yt-dlp/jobs/{job}/file"):
        r = site.get(path, headers=ann)
        assert (r.status_code, why(r)) == (403, "closed")
    assert why(ask(site, ann)) == "closed"
    assert state(site, ann)["message"] == yt.SAY["closed"]
    spend(site, 1, OWNER)
    switch(site, True)
    assert ask(site, ann).status_code == 200


def test_closing_works_with_home_out_of_reach_and_opening_does_not(site, home, monkeypatch):
    monkeypatch.setattr(yt, "HOME", "127.0.0.1:1")
    assert switch(site, False).status_code == 200
    assert switch(site, True).status_code == 503
    monkeypatch.setattr(yt, "HOME", home.address)
    assert why(ask(site, guest())) == "closed"


def test_youtube_turning_home_away_closes_it_for_guests_until_the_owner_opens(site, home):
    ann, ben = guest(), guest("203.0.113.2")
    home.plan(error="Sign in to confirm you’re not a bot.")
    wait(site, ask(site, ann).json()["job"], ann)
    assert why(ask(site, ben)) == "closed"
    assert state(site, ben) == {"ok": False, "left": 5, "message": yt.SAY["closed"]}
    shown = state(site, OWNER)
    assert shown["ok"] and shown["guests"] == {"open": False, "today": 1, "refused": True}
    home.plan()
    switch(site, True)
    assert ask(site, ben).status_code == 200


def test_every_reason_home_gives_has_a_sentence():
    source = (Path(__file__).resolve().parent.parent / "yt-box" / "yt_box.py").read_text()
    words = set(re.findall(r'(?:Refused\(|return )"([a-z]+)"', source))
    words.discard("owner")   # a tier's name
    assert {"refused", "disk", "live"} <= words and words <= set(yt.SAY)


def test_only_the_owners_page_has_the_switch(site, monkeypatch):
    repo = Path(__file__).resolve().parent.parent
    html = (repo / "api" / "templates" / "ytdlp.html").read_text()
    monkeypatch.setattr(yt, "_tmpl", lambda name: html)
    monkeypatch.setattr(yt, "_render_page", lambda active, html, **kw: html)
    assert 'id="yt-guests"' in site.get("/yt-dlp", headers=OWNER).text
    page = site.get("/yt-dlp", headers=guest())
    assert page.status_code == 200 and "yt-guests" not in page.text and "yt-link" in page.text
