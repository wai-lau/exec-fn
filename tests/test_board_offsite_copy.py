"""scripts/board-offsite-copy.sh: the nightly encrypted copy of the board, against a local folder
standing in for GitHub and a fake `curl` (no network, no real data, no real key)."""
import gzip
import os
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "board-offsite-copy.sh"
TODAY = date.today().isoformat()
KEY = "made-up-key"

pytestmark = pytest.mark.skipif(not (shutil.which("gpg") and shutil.which("git")),
                                reason="needs gpg and git")


class Box:
    def __init__(self, tmp):
        self.tmp, self.remote = tmp, tmp / "hub" / "me" / "copies.git"
        for d in ("backups", "log", "bin", "home"):
            (tmp / d).mkdir()
        subprocess.run(["git", "init", "-q", "--bare", self.remote], check=True)
        (tmp / "env").write_text(f'OTHER=1\nAPI_KEY="{KEY}"\n')
        (tmp / "repo").write_text("me/copies\n")
        self.stranger_sees("404")
        for name in ("rd", "profile"):
            self.backup(name).write_bytes(gzip.compress(f'{{"{name}": 1}}'.encode()))

    def backup(self, name):
        return self.tmp / "backups" / f"{TODAY}__{name}.json.gz"

    def stranger_sees(self, code):
        curl = self.tmp / "bin" / "curl"
        curl.write_text(f"#!/bin/sh\nprintf {code}\n")
        curl.chmod(0o755)

    def run(self):
        env = {"PATH": f"{self.tmp}/bin:{os.environ['PATH']}", "HOME": f"{self.tmp}/home",
               "BOARD_COPY_DIR": f"{self.tmp}/backups", "BOARD_COPY_ENV": f"{self.tmp}/env",
               "BOARD_COPY_REPO_FILE": f"{self.tmp}/repo", "BOARD_COPY_LOG_DIR": f"{self.tmp}/log",
               "BOARD_COPY_GITHUB": f"{self.tmp}/hub/"}
        code = subprocess.run(["bash", SCRIPT], env=env, timeout=60).returncode
        return code, (self.tmp / "log" / f"{TODAY}__boardcopy.log").read_text()

    def git(self, *args):
        return subprocess.run(["git", "-C", self.remote, *args], check=True,
                              capture_output=True).stdout

    def branches(self):
        return self.git("for-each-ref", "--format=%(refname:short)").decode().split()


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)


def test_the_copy_opens_with_the_login_key_and_holds_both_files(box):
    code, log = box.run()
    assert code == 0 and "ok: " in log and "FAILED" not in log, log
    assert box.branches() == [f"board-copy/{TODAY}"]
    sealed = box.git("show", f"board-copy/{TODAY}:board.tar.gpg")
    assert b"rd.json" not in sealed and KEY not in log
    out = box.tmp / "out"
    out.mkdir()
    (box.tmp / "sealed").write_bytes(sealed)
    (box.tmp / "home" / ".gnupg").mkdir(mode=0o700)
    tar = subprocess.run(["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback",
                          "--passphrase", KEY, "-d", box.tmp / "sealed"], check=True,
                         capture_output=True, env={**os.environ, "HOME": f"{box.tmp}/home"}).stdout
    subprocess.run(["tar", "x", "-C", out], input=tar, check=True)
    assert gzip.decompress((out / f"{TODAY}__rd.json.gz").read_bytes()) == b'{"rd": 1}'
    assert (out / f"{TODAY}__profile.json.gz").exists()


def test_a_second_run_the_same_day_changes_nothing(box):
    box.run()
    first = box.git("rev-parse", f"board-copy/{TODAY}")
    code, log = box.run()
    assert code == 0 and "already there" in log
    assert box.git("rev-parse", f"board-copy/{TODAY}") == first


def test_old_copies_go_but_months_and_other_branches_stay(box):
    box.run()
    old = date.today() - timedelta(days=40)
    old = old.replace(day=15)
    recent = (date.today() - timedelta(days=3)).isoformat()
    month = old.replace(day=1).isoformat()
    for name in (f"board-copy/{old}", f"board-copy/{recent}", f"board-copy/{month}",
                 "main", "board-copy/notes"):
        box.git("branch", name, f"board-copy/{TODAY}")
    box.git("branch", "-D", f"board-copy/{TODAY}")
    code, log = box.run()
    assert code == 0 and f"dropped {old}" in log, log
    assert set(box.branches()) == {"main", "board-copy/notes", f"board-copy/{recent}",
                                   f"board-copy/{month}", f"board-copy/{TODAY}"}


@pytest.mark.parametrize("breaks, says", [
    (lambda b: b.backup("rd").unlink(), "no backup"),
    (lambda b: b.backup("rd").write_bytes(b"not gzip"), "damaged"),
    (lambda b: (b.backup("rd").unlink(), b.backup("rd").symlink_to(b.tmp / "env")), "no backup"),
    (lambda b: b.stranger_sees("200"), "may not be private"),
    (lambda b: b.stranger_sees("000"), "may not be private"),
    (lambda b: (b.tmp / "env").write_text("OTHER=1\n"), "no API_KEY"),
    (lambda b: (b.tmp / "repo").unlink(), "no repo named"),
    (lambda b: shutil.rmtree(b.remote), "could not push"),
])
def test_anything_wrong_is_logged_as_failed_and_nothing_is_sent(box, breaks, says):
    breaks(box)
    code, log = box.run()
    assert code == 1 and "FAILED: " in log and says in log, log
    assert not box.remote.exists() or box.branches() == []
