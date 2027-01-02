#!/usr/bin/env python3
"""The home half of wai-lau.net/yt-dlp: turns a YouTube video id into a sound file.

YouTube refuses the droplet's address, so the download runs on the home server. This listens on
127.0.0.1:8133 only; yt-tunnel.service carries that one port to the droplet's docker bridge, where
api/routes_ytdlp.py is its only caller. Standard library only, its own user, no secret.

It trusts its caller with nothing it can check itself: a request holds a video id (11 characters,
never an address), one of two forms and who asks. The address is rebuilt here, yt-dlp gets an
argument list (no shell) and may use its YouTube extractor only. Guests' limits are held here
too, though the site holds them first. The owner has none (owner rule, 2027-01-01).

    GET  /health            POST /jobs {video, form, who}     GET /jobs/<job>        (X-Who)
    POST /guests {open}     GET  /jobs/<job>/file (X-Who)
"""
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VIDEO = re.compile(r"[A-Za-z0-9_-]{11}")
WHO = re.compile(r"owner|[0-9a-f]{32}")
JOB_PATH = re.compile(r"/jobs/([A-Za-z0-9_-]{22})(/file)?")
# Each form is a sound stream as YouTube has it, moved into a plain sound file without a
# conversion. "m4a" is the one that every phone plays.
FORMS = {"best": "bestaudio", "m4a": "bestaudio[ext=m4a]"}

GUEST_SECONDS = 20 * 60
GUEST_BYTES = 60 * 10**6
GUEST_JOBS_A_DAY = 30
MAX_WAITING = 10            # guests' jobs in the queue
KEEP_S = 30 * 60            # a finished file; a file being fetched stays until that ends
FREE_BYTES = 8 * 10**9      # the disk never gets fuller than this, whoever asks
FETCHES = 2                 # of one file at once: a browser may ask again before it drops the first
STALL_S = 180               # no new byte for this long ends a download
LOOK_S = 120                # to read what a video is
GUEST_RUN_S = 15 * 60
# Bytes a second: (from YouTube, to the site). The line measured 133 Mbit/s down and 110 up on
# 2027-01-02 and also carries the TV streams, so a guest gets about a tenth of it.
RATES = {"guest": (2 * 10**6, 10**6), "owner": (6 * 10**6, 4 * 10**6)}


@dataclass
class Job:
    who: str
    video: str
    form: str
    id: str = field(default_factory=lambda: secrets.token_urlsafe(16))
    state: str = "waiting"   # waiting, reading, downloading, ready, failed
    error: str = ""
    title: str = ""
    seconds: float = 0
    percent: int = 0
    path: Path | None = None
    done_at: float = 0
    fetching: int = 0

    @property
    def tier(self) -> str:
        return "owner" if self.who == "owner" else "guest"

    def public(self) -> dict:
        return {"job": self.id, "state": self.state, "error": self.error, "title": self.title,
                "seconds": self.seconds, "percent": self.percent,
                "bytes": self.path.stat().st_size if self.path else 0,
                "ext": self.path.suffix[1:] if self.path else ""}


class Refused(Exception):
    """Why a job was not taken or did not finish, as one word the site turns into a sentence."""


class Pace:
    """One tier's share of the line to the site, however many files it fetches at once."""

    def __init__(self, rate: int):
        self.rate, self.free_at, self.lock = rate, 0.0, threading.Lock()

    def wait(self, n: int) -> None:
        with self.lock:
            now = time.monotonic()
            start = max(now, self.free_at)
            self.free_at = start + n / self.rate
        time.sleep(max(0.0, start - now))


def what_went_wrong(text: str) -> str:
    """yt-dlp's error output as one word. "refused" is YouTube turning this address away; nothing
    here tries to get round that."""
    low = text.lower()
    if any(s in low for s in ("not a bot", "http error 429", "too many requests",
                              "rate-limited by youtube")):
        return "refused"
    if "confirm your age" in low or "age-restricted" in low:
        return "age"
    if "requested format is not available" in low:
        return "form"
    if "live event will begin" in low or "premieres in" in low:
        return "live"
    if any(s in low for s in ("private video", "video unavailable", "not available", "removed",
                              "members-only", "join this channel", "terminated")):
        return "unavailable"
    if "no space left" in low:
        return "disk"
    return "failed"


class Box:
    def __init__(self, state_dir: Path, yt_dlp: Path, cache_dir: Path | None = None):
        self.files = state_dir / "jobs"
        self.store = state_dir / "state.json"
        self.yt_dlp, self.cache_dir = yt_dlp, cache_dir or state_dir / "cache"
        self.cond = threading.Condition()
        self.jobs: dict[str, Job] = {}
        self.queue: list[Job] = []
        self.pace = {tier: Pace(up) for tier, (_, up) in RATES.items()}
        shutil.rmtree(self.files, ignore_errors=True)   # a restart forgets every job
        self.files.mkdir(parents=True)
        self.saved = {"guests_open": True, "closed_by": "", "day": "", "guest_jobs": 0}
        if self.store.exists():
            self.saved.update(json.loads(self.store.read_text()))

    # ── what the site asks ────────────────────────────────────────────────────
    def _save(self) -> None:
        tmp = self.store.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.saved))
        tmp.replace(self.store)

    def _today(self) -> dict:
        day = time.strftime("%Y-%m-%d")
        if self.saved["day"] != day:
            self.saved.update(day=day, guest_jobs=0)
        return self.saved

    def add(self, who: str, video: str, form: str) -> Job:
        job = Job(who, video, form)
        with self.cond:
            if shutil.disk_usage(self.files).free < FREE_BYTES:
                raise Refused("disk")
            if job.tier == "guest":
                self._admit_guest(job)
            self.jobs[job.id] = job
            self.queue.append(job)
            self.cond.notify_all()
        return job

    def _admit_guest(self, job: Job) -> None:
        today = self._today()
        if not today["guests_open"]:
            raise Refused("closed")
        if today["guest_jobs"] >= GUEST_JOBS_A_DAY:
            raise Refused("day")
        mine = [j for j in self.jobs.values() if j.who == job.who]
        if any(j.state not in ("ready", "failed") for j in mine):
            raise Refused("busy")
        if sum(j.tier == "guest" for j in self.queue) >= MAX_WAITING:
            raise Refused("full")
        for old in mine:    # a guest keeps one file
            self._drop(old)
        today["guest_jobs"] += 1
        self._save()

    def find(self, job_id: str, who: str) -> Job | None:
        """A job is only ever shown to the one who asked for it."""
        job = self.jobs.get(job_id)
        return job if job and secrets.compare_digest(job.who, who) else None

    def set_guests(self, is_open: bool, closed_by: str = "owner") -> None:
        """The guests' switch. Closing also ends their jobs and removes their files. It closes by
        itself when YouTube turns this address away, and only the owner opens it again."""
        with self.cond:
            self.saved.update(guests_open=is_open, closed_by="" if is_open else closed_by)
            self._save()
            if is_open:
                return
            for job in [j for j in self.jobs.values() if j.tier == "guest"]:
                self._drop(job)     # _watch ends the one that is running

    def health(self) -> dict:
        with self.cond:
            today = self._today()
            return {"ok": self.yt_dlp.exists(), "guests_open": today["guests_open"],
                    "closed_by": today["closed_by"],
                    "guest_jobs_today": today["guest_jobs"], "waiting": len(self.queue),
                    "yt_dlp_age_days": self._age_days(),
                    "disk_ok": shutil.disk_usage(self.files).free >= FREE_BYTES}

    def _age_days(self) -> int | None:
        """Days since yt-update.timer last reached the release page."""
        try:
            return int((time.time() - (self.yt_dlp.parent / "checked").stat().st_mtime) / 86400)
        except OSError:
            return None

    def _drop(self, job: Job) -> None:
        self.jobs.pop(job.id, None)
        if job in self.queue:
            self.queue.remove(job)
        shutil.rmtree(self.files / job.id, ignore_errors=True)

    def sweep(self, now: float) -> None:
        with self.cond:
            for job in list(self.jobs.values()):
                if job.done_at and not job.fetching and now - job.done_at > KEEP_S:
                    self._drop(job)

    # ── one job at a time, the owner's first ──────────────────────────────────
    def next_job(self) -> Job:
        with self.cond:
            while not self.queue:
                self.cond.wait()
            job = min(self.queue, key=lambda j: j.tier != "owner")   # min keeps the order of ties
            self.queue.remove(job)
            job.state = "reading"
            return job

    def work(self, job: Job) -> None:
        started = time.monotonic()
        try:
            (self.files / job.id).mkdir()
            self._look(job)
            self._download(job)
            job.state = "ready"
        except Refused as e:
            job.error, job.state = str(e), "failed"
            if job.error == "refused":
                self.set_guests(False, "refused")
        except Exception as e:   # the worker must outlive any one video
            print(f"job error: {type(e).__name__}", flush=True)
            job.error, job.state = "failed", "failed"
        finally:
            job.done_at = time.time()
            if job.state == "failed" or job.id not in self.jobs:
                shutil.rmtree(self.files / job.id, ignore_errors=True)
        # No video, title or asker here: the log says how it goes, not what is fetched.
        print(f"{job.tier} {job.state} {job.error} {time.monotonic() - started:.0f}s", flush=True)

    def _command(self, job: Job) -> list[str]:
        return [sys.executable, "-I", str(self.yt_dlp), "--ignore-config", "--no-plugin-dirs",
                "--cache-dir", str(self.cache_dir), "--use-extractors", "youtube",
                "--no-js-runtimes", "--js-runtimes", "node", "--no-remote-components",
                "--force-ipv4", "--socket-timeout", "20", "--no-playlist", "--no-warnings",
                "--limit-rate", str(RATES[job.tier][0]), "-f", FORMS[job.form]]

    def _look(self, job: Job) -> None:
        """Read what the video is and say no before a byte of sound is fetched."""
        url = f"https://www.youtube.com/watch?v={job.video}"
        info_file = self.files / job.id / "info.json"
        with open(info_file, "wb") as out:
            self._run(job, [*self._command(job), "--dump-single-json", "--", url], LOOK_S, out)
        info = json.loads(info_file.read_text())
        if info.get("id") != job.video or info.get("_type", "video") != "video":
            raise Refused("unavailable")
        job.title = str(info.get("title") or "")[:300]
        job.seconds = info.get("duration") or 0
        if info.get("live_status") in ("is_live", "is_upcoming", "post_live") or not job.seconds:
            raise Refused("live")
        size = info.get("filesize") or info.get("filesize_approx") or 0
        if job.tier == "guest" and job.seconds > GUEST_SECONDS:
            raise Refused("long")
        if job.tier == "guest" and size > GUEST_BYTES:
            raise Refused("big")
        # the stream and the sound file made from it are both there for a moment
        if shutil.disk_usage(self.files).free - 2 * size < FREE_BYTES:
            raise Refused("disk")

    def _download(self, job: Job) -> None:
        job.state, folder = "downloading", self.files / job.id
        self._run(job, [
            *self._command(job), "--load-info-json", str(folder / "info.json"),
            "--extract-audio", "--audio-format", "best", "--newline", "--progress",
            "--progress-template", "download:%(progress.downloaded_bytes)s "
            "%(progress.total_bytes,progress.total_bytes_estimate)s",
            "-o", str(folder / "sound.%(ext)s")], GUEST_RUN_S if job.tier == "guest" else None)
        found = [p for p in folder.glob("sound.*") if p.suffix in (".opus", ".m4a", ".ogg", ".mp3")]
        if len(found) != 1:
            raise Refused("failed")
        job.path, job.percent = found[0], 100

    def _run(self, job: Job, cmd: list[str], limit_s: float | None, out=None) -> None:
        """Run yt-dlp to its end, or end it: over its time, stalled, too big, the disk too full."""
        folder = self.files / job.id
        with open(folder / "err.txt", "wb") as err, open(folder / "out.txt", "wb") as log:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out or log, stderr=err,
                                    start_new_session=True, cwd=folder)
            try:
                why = self._watch(job, proc, limit_s)
            finally:
                kill(proc)
                proc.wait()
        if why:
            raise Refused(why)
        if job.id not in self.jobs:
            raise Refused("closed")
        if proc.returncode:
            raise Refused(what_went_wrong((folder / "err.txt").read_text(errors="replace")))

    def _watch(self, job: Job, proc: subprocess.Popen, limit_s: float | None) -> str:
        folder, started = self.files / job.id, time.monotonic()
        size, grew_at = -1, started
        while not ended(proc, 0.2):
            if job.id not in self.jobs:
                return "closed"
            now, before = time.monotonic(), size
            size = sum(sizes(folder))
            if size != before:
                grew_at = now
            self._read_progress(job, folder / "out.txt")
            if limit_s and now - started > limit_s or now - grew_at > STALL_S:
                return "slow"
            if job.tier == "guest" and size > 2 * GUEST_BYTES + 10**7:
                return "big"
            if shutil.disk_usage(folder).free < FREE_BYTES:
                return "disk"
        return ""

    def _read_progress(self, job: Job, log: Path) -> None:
        if job.state != "downloading":
            return
        with open(log, "rb") as f:
            f.seek(max(0, log.stat().st_size - 200))
            lines = f.read().decode(errors="replace").splitlines()
        for line in reversed(lines):
            if m := re.fullmatch(r"(\d+) (\d+)(?:\.\d+)?", line.strip()):
                job.percent = min(99, int(100 * int(m[1]) / max(1, int(m[2]))))
                return


def sizes(folder: Path):
    for p in folder.iterdir():
        try:
            yield p.stat().st_size
        except OSError:   # renamed while we looked
            pass


def ended(proc: subprocess.Popen, within_s: float) -> bool:
    try:
        proc.wait(within_s)
        return True
    except subprocess.TimeoutExpired:
        return False


def kill(proc: subprocess.Popen) -> None:
    """End yt-dlp and what it started (node, ffmpeg); nothing to do when it has ended itself."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


class Handler(BaseHTTPRequestHandler):
    box: Box
    timeout = 60
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def _answer(self, status: int, data: dict) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= 1000:
            raise ValueError("body size")
        data = json.loads(self.rfile.read(n))
        if not isinstance(data, dict):
            raise ValueError("not an object")
        return data

    def do_POST(self):
        try:
            data = self._body()
            if self.path == "/guests" and isinstance(data.get("open"), bool):
                self.box.set_guests(data["open"])
                return self._answer(200, {"guests_open": data["open"]})
            who, video, form = (str(data.get(k, "")) for k in ("who", "video", "form"))
            if (self.path != "/jobs" or form not in FORMS or not WHO.fullmatch(who)
                    or not VIDEO.fullmatch(video)):
                raise ValueError("not a job")
        except ValueError:
            return self._answer(400, {"error": "bad"})
        try:
            self._answer(200, self.box.add(who, video, form).public())
        except Refused as e:
            self._answer(409, {"error": str(e)})

    def do_GET(self):
        if self.path == "/health":
            return self._answer(200, self.box.health())
        m = JOB_PATH.fullmatch(self.path)
        job = m and self.box.find(m[1], self.headers.get("X-Who") or "")
        if not job or m[2] and job.state != "ready":
            return self._answer(404, {"error": "gone"})
        if not m[2]:
            return self._answer(200, job.public())
        self._send_file(job)

    def _send_file(self, job: Job) -> None:
        with self.box.cond:
            if job.fetching >= FETCHES:
                return self._answer(409, {"error": "busy"})
            job.fetching += 1
        started = time.monotonic()
        try:
            with open(job.path, "rb") as f:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
                self.send_header("Connection", "close")
                self.close_connection = True
                self.end_headers()
                while chunk := f.read(64 * 1024):
                    if job.id not in self.box.jobs:   # the guests' switch was closed
                        return
                    if job.tier == "guest" and time.monotonic() - started > KEEP_S:
                        return   # held open on purpose, byte by byte
                    self.box.pace[job.tier].wait(len(chunk))
                    self.wfile.write(chunk)
        except OSError:   # the browser went away, or the file did
            self.close_connection = True
        finally:
            with self.box.cond:
                job.fetching -= 1


def serve(box: Box, port: int) -> ThreadingHTTPServer:
    """Start the worker and the cleaner, and return the server, ready for serve_forever()."""
    def worker():
        while True:
            box.work(box.next_job())

    def cleaner():
        while True:
            time.sleep(30)
            box.sweep(time.time())

    for task in (worker, cleaner):
        threading.Thread(target=task, daemon=True).start()
    return ThreadingHTTPServer(("127.0.0.1", port), type("BoxHandler", (Handler,), {"box": box}))


if __name__ == "__main__":
    serve(Box(Path(os.environ["STATE_DIRECTORY"]), Path(os.environ["YT_DLP"]),
              Path(os.environ["CACHE_DIRECTORY"])), 8133).serve_forever()
