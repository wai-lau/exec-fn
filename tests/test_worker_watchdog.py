"""api/worker-watchdog.sh ends a supervisor whose worker died or hung, and leaves a live one alone.

The toy server is shaped like `uvicorn --reload`: a supervisor that holds the socket, starts one
worker, never looks at it again, and on TERM stops the worker and waits for it without a limit.
"""
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

API = Path(__file__).resolve().parent.parent / "api"
WATCHDOG = API / "worker-watchdog.sh"

TOY = r'''
import http.server, os, signal, socket, sys, threading
stop = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: stop.set())
sock = socket.socket(); sock.bind(("127.0.0.1", int(sys.argv[1]))); sock.listen(16)
pid = os.fork()
if pid == 0:
    signal.signal(signal.SIGTERM, signal.SIG_IGN if sys.argv[2] == "stubborn" else signal.SIG_DFL)
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(500); self.end_headers()   # an error is still an answer
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H, bind_and_activate=False)
    srv.socket = sock
    srv.serve_forever()
print("worker", pid, flush=True)
stop.wait()
try: os.kill(pid, signal.SIGTERM)
except ProcessLookupError: pass
os.waitpid(pid, 0)
print("supervisor done", flush=True)
'''


@pytest.fixture
def toy(tmp_path):
    """start(mode) -> (supervisor Popen, worker pid, log path), watched as entrypoint.sh does it."""
    started = []

    def start(mode="normal"):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        log = tmp_path / "log"
        env = dict(os.environ, WATCHDOG_START="1", WATCHDOG_EVERY="0.2", WATCHDOG_TIMEOUT="0.5",
                   WATCHDOG_MISSES="4", WATCHDOG_KILL_AFTER="1")
        with log.open("w") as out:
            proc = subprocess.Popen(
                ["bash", "-c", '"$0" "$$" "http://127.0.0.1:$1/" & exec "$2" -c "$3" "$1" "$4"',
                 str(WATCHDOG), str(port), sys.executable, TOY, mode],
                env=env, stdout=out, stderr=out, start_new_session=True)
        started.append(proc)
        deadline = time.time() + 5
        while not (m := re.search(r"worker (\d+)", log.read_text())):
            assert time.time() < deadline, "the toy server did not start"
            time.sleep(0.05)
        return proc, int(m.group(1)), log

    yield start
    for proc in started:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


def _acted(log):
    return log.read_text().count("[watchdog]")


def test_a_killed_worker_ends_the_supervisor(toy):
    proc, worker, log = toy()
    time.sleep(1.5)                       # past the start delay, with checks answered
    os.kill(worker, signal.SIGKILL)
    assert proc.wait(timeout=8) == 0
    assert _acted(log) == 1, log.read_text()


def test_a_hung_worker_that_ignores_term_is_killed(toy):
    proc, worker, log = toy("stubborn")
    os.kill(worker, signal.SIGSTOP)
    assert proc.wait(timeout=10) == 0
    assert _acted(log) == 2, log.read_text()


def test_a_live_site_and_a_short_gap_are_left_alone(toy):
    proc, worker, log = toy()
    os.kill(worker, signal.SIGSTOP)       # silent through the start delay and one or two checks
    time.sleep(1.6)
    os.kill(worker, signal.SIGCONT)
    time.sleep(3)
    assert proc.poll() is None
    assert _acted(log) == 0, log.read_text()


def test_the_image_has_it_and_entrypoint_starts_it():
    assert '\n/usr/local/bin/worker-watchdog.sh "$$" &\n' in (API / "entrypoint.sh").read_text()
    assert "api/worker-watchdog.sh" in (API / "Dockerfile").read_text()
    deploy = (API.parent / "scripts/deploy.sh").read_text()
    assert re.search(r'build=".*api/worker-watchdog\.sh', deploy)   # editing it rebuilds
