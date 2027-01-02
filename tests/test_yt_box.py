"""yt-box/yt_box.py, the home half of /yt-dlp: what it runs, whom it serves first, what it refuses.

yt-dlp is made up (fake_ytbox.py); no test reaches YouTube or the home server."""
import sys
import time
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_ytbox import Home, yt_box  # noqa: E402

VIDEO = "abcDEF_-123"
ANN, BEN = "a" * 32, "b" * 32


@pytest.fixture
def home(tmp_path):
    h = Home(tmp_path)
    yield h
    h.stop()


def ask(home, who=ANN, video=VIDEO, form="best"):
    return httpx.post(f"http://{home.address}/jobs",
                      json={"who": who, "video": video, "form": form})


def look(home, job, who=ANN, tail=""):
    return httpx.get(f"http://{home.address}/jobs/{job}{tail}", headers={"X-Who": who})


def wait(home, job, who=ANN, until=("ready", "failed"), limit=8.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        r = look(home, job, who)
        if r.status_code != 200 or r.json()["state"] in until:
            return r.json()
        time.sleep(0.03)
    raise AssertionError(f"still {r.json()}")


def made(home, **kw):
    return wait(home, ask(home, **kw).json()["job"], kw.get("who", ANN))


def test_a_video_becomes_a_sound_file(home):
    job = made(home)
    assert (job["state"], job["title"]) == ("ready", "A song")
    assert (job["ext"], job["bytes"]) == ("opus", 1000)
    assert look(home, job["job"], tail="/file").content == b"s" * 1000


def test_yt_dlp_gets_a_rebuilt_address_and_one_extractor(home):
    made(home, form="m4a")
    first, second = home.calls()
    assert first[-2:] == ["--", f"https://www.youtube.com/watch?v={VIDEO}"]
    assert not any("://" in a for a in second)
    for call in (first, second):
        assert call[call.index("--use-extractors") + 1] == "youtube"
        assert {"--ignore-config", "--no-plugin-dirs", "--no-playlist",
                "--no-remote-components"} <= set(call)
        assert not any("cookies" in a for a in call)
        assert call[call.index("-f") + 1] == "bestaudio[ext=m4a]"
    assert second[second.index("--audio-format") + 1] == "best"   # no conversion


@pytest.mark.parametrize("body", [
    {"video": "https://192.168.2.1/"}, {"video": "abcDEF_-12"}, {"video": VIDEO + "\n"},
    {"video": "--exec=id.."[:11] + "x"}, {"form": "bestvideo"}, {"who": "admin"}, {"who": ""}])
def test_anything_but_a_video_id_is_refused(home, body):
    assert ask(home, **body).status_code == 400
    assert home.calls() == []


@pytest.mark.parametrize("raw", [b"", b"[]", b"{", b'"x"', b"{" + b" " * 2000 + b"}"])
def test_a_broken_request_is_refused(home, raw):
    assert httpx.post(f"http://{home.address}/jobs", content=raw).status_code == 400


def test_a_job_is_only_shown_to_who_asked(home):
    job = made(home)["job"]
    for who in (BEN, "owner", ""):
        assert look(home, job, who).status_code == 404
        assert look(home, job, who, "/file").status_code == 404
    assert httpx.get(f"http://{home.address}/jobs/../state.json").status_code == 404


@pytest.mark.parametrize("info, word", [
    ({"live_status": "is_live"}, "live"), ({"live_status": "is_upcoming"}, "live"),
    ({"live_status": "post_live"}, "live"), ({"duration": None}, "live"),
    ({"duration": 1201}, "long"), ({"filesize": 61 * 10**6}, "big"),
    ({"filesize": None, "filesize_approx": 61 * 10**6}, "big"),
    ({"id": "other_video"}, "unavailable"), ({"_type": "playlist"}, "unavailable")])
def test_a_guest_is_refused_before_any_sound_is_fetched(home, info, word):
    home.plan(info=info)
    job = made(home)
    assert (job["state"], job["error"]) == ("failed", word)
    assert len(home.calls()) == 1


def test_the_owner_has_no_limit_on_length_size_or_number(home, monkeypatch):
    monkeypatch.setattr(yt_box, "FREE_BYTES", 0)
    home.plan(info={"duration": 12 * 3600, "filesize": 10**9})
    with home.box.cond:
        home.box._today()["guest_jobs"] = yt_box.GUEST_JOBS_A_DAY
        home.box.saved["guests_open"] = False
    jobs = [ask(home, "owner").json()["job"] for _ in range(4)]
    assert [wait(home, j, "owner")["state"] for j in jobs] == ["ready"] * 4
    assert "--limit-rate" in home.calls()[0]


def test_the_owner_goes_before_waiting_guests(home):
    home.plan(look_s=0.5)
    first = ask(home, ANN).json()["job"]
    wait(home, first, ANN, until=("reading",))
    guest, owner = ask(home, BEN).json()["job"], ask(home, "owner").json()["job"]
    wait(home, owner, "owner")
    assert look(home, guest, BEN).json()["state"] in ("waiting", "reading")
    assert wait(home, guest, BEN)["state"] == "ready"


def test_a_guest_has_one_job_at_a_time_and_one_file(home):
    home.plan(look_s=0.3)
    first = ask(home).json()["job"]
    assert ask(home).json() == {"error": "busy"}
    wait(home, first)
    second = ask(home).json()["job"]
    assert look(home, first).status_code == 404
    assert not (home.box.files / first).exists()
    wait(home, second)


def test_guests_together_get_thirty_a_day(home, monkeypatch):
    monkeypatch.setattr(yt_box, "GUEST_JOBS_A_DAY", 2)
    made(home)
    made(home, who=BEN)
    assert ask(home, "c" * 32).json() == {"error": "day"}
    again = yt_box.Box(home.folder / "state", home.folder / "yt-dlp")   # a restart keeps the count
    assert again.saved["guest_jobs"] == 2
    monkeypatch.setattr(yt_box.time, "strftime", lambda _: "2099-01-01")
    assert made(home, who=BEN)["state"] == "ready"


@pytest.mark.parametrize("text, word", [
    ("Sign in to confirm you’re not a bot.", "refused"), ("HTTP Error 429: Too Many", "refused"),
    ("The current session has been rate-limited by YouTube", "refused"),
    ("Sign in to confirm your age", "age"), ("Private video.", "unavailable"),
    ("This live event will begin in 2 hours.", "live"),
    ("Requested format is not available", "form"), ("something new", "failed")])
def test_youtubes_answer_as_one_word(text, word):
    assert yt_box.what_went_wrong(text) == word


def test_when_youtube_turns_home_away_guests_are_closed_out(home):
    home.plan(error="Sign in to confirm you’re not a bot.")
    made(home, who="owner")
    health = httpx.get(f"http://{home.address}/health").json()
    assert (health["guests_open"], health["closed_by"]) == (False, "refused")
    assert ask(home).json() == {"error": "closed"}
    assert len(home.calls()) == 1                       # no second try, by another way or the same
    home.plan()
    httpx.post(f"http://{home.address}/guests", json={"open": True})
    assert made(home)["state"] == "ready"


def downloading(home) -> list[str]:
    """The made-up yt-dlps that still run."""
    found = []
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            line = p.read_bytes().decode(errors="replace")
        except OSError:     # ended meanwhile
            continue
        if str(home.folder / "yt-dlp") in line:
            found.append(line)
    return found


def test_closing_ends_a_guests_download_and_removes_the_files(home):
    done = made(home, who=BEN)["job"]
    home.plan(parts=200, part_s=0.05)
    running = ask(home).json()["job"]
    wait(home, running, until=("downloading",))
    mine = ask(home, "owner").json()["job"]
    httpx.post(f"http://{home.address}/guests", json={"open": False})
    assert look(home, done, BEN).status_code == look(home, running).status_code == 404
    home.plan()
    wait(home, mine, "owner", limit=3)      # the worker went on at once
    assert not downloading(home)
    assert not (home.box.files / done).exists() and not (home.box.files / running).exists()


def test_a_download_that_grows_past_the_limit_is_stopped(home, monkeypatch):
    monkeypatch.setattr(yt_box, "GUEST_BYTES", 10**6)
    home.plan(parts=60, part=10**6, part_s=0.05, info={"filesize": None})
    assert made(home)["error"] == "big"


def test_a_stalled_download_is_stopped(home, monkeypatch):
    monkeypatch.setattr(yt_box, "STALL_S", 0.5)
    home.plan(parts=2, part_s=30)
    assert made(home, who="owner")["error"] == "slow"


def test_a_full_disk_stops_everyone(home, monkeypatch):
    monkeypatch.setattr(yt_box, "FREE_BYTES", 10**18)
    assert ask(home, "owner").json() == {"error": "disk"}
    assert httpx.get(f"http://{home.address}/health").json()["disk_ok"] is False


def test_files_go_after_half_an_hour_unless_one_is_being_fetched(home):
    job = made(home)["job"]
    home.box.sweep(time.time() + yt_box.KEEP_S - 5)
    assert look(home, job).status_code == 200
    home.box.jobs[job].fetching = 1
    home.box.sweep(time.time() + yt_box.KEEP_S + 5)
    assert look(home, job).status_code == 200
    home.box.jobs[job].fetching = 0
    home.box.sweep(time.time() + yt_box.KEEP_S + 5)
    assert look(home, job).status_code == 404 and not (home.box.files / job).exists()


def test_guests_share_one_pace_to_the_site(home):
    """Two files at once take as long as both after each other: together they get the one share."""
    pace = yt_box.Pace(100_000)
    start = time.monotonic()
    for _ in range(4):
        pace.wait(10_000)
    assert 0.28 < time.monotonic() - start < 0.6


def test_the_log_names_no_video_and_no_asker(home, capfd):
    made(home)
    home.plan(error="Private video " + VIDEO)
    made(home, who=BEN)
    time.sleep(0.1)
    out = capfd.readouterr().out
    assert "guest ready" in out and "guest failed unavailable" in out
    assert not any(s in out for s in (VIDEO, ANN, BEN, "A song"))
