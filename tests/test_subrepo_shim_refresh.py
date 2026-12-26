"""How a sub repo cloned alone keeps its .exec-fn/ tooling copy current
(scripts/subrepo-pre-commit, ARCHITECTURE.md §1e), run against a throwaway
exec-fn whose hook prints its own version.

A refresh once fetched, failed to update, said nothing of why and then counted
as fresh for an hour, so a commit ran a hook three days old (2026-12-26).
"""
import os
import subprocess
from pathlib import Path

import pytest

SHIM = Path(__file__).resolve().parent.parent / "scripts" / "subrepo-pre-commit"
_ID = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null"]


def _git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", *_ID, *args], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


class Tooling:
    def __init__(self, tmp):
        self.origin, self.app = tmp / "exec-fn", tmp / "app"
        self.copy = self.app / ".exec-fn"
        (self.origin / "scripts").mkdir(parents=True)
        self.app.mkdir()
        for d in (self.origin, self.app):
            _git(d, "init", "-q", "-b", "master")
        _git(self.origin, "config", "uploadpack.allowFilter", "true")
        self.publish("one")

    def publish(self, version, *commit_args):
        s = self.origin / "scripts"
        (s / "tooling-paths.txt").write_text("/scripts/pre-commit\n/scripts/tooling-paths.txt\n")
        (s / "pre-commit").write_text(f"#!/bin/sh\necho hook {version}\n")
        (s / "pre-commit").chmod(0o755)
        _git(self.origin, "add", "-A")
        _git(self.origin, "commit", "-q", "-m", version, *commit_args)

    def commit_hook(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["EXEC_FN_URL"] = f"file://{self.origin}"
        r = subprocess.run(["bash", str(SHIM)], cwd=self.app, env=env,
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout + r.stderr

    def an_hour_later(self):
        for f in self.copy.glob(".git/*"):
            if f.is_file():
                os.utime(f, (1, 1))


@pytest.fixture
def tooling(tmp_path):
    t = Tooling(tmp_path)
    assert "hook one" in t.commit_hook()
    return t


def test_it_refreshes_after_an_hour_and_not_before(tooling):
    tooling.an_hour_later()
    assert "hook one" in tooling.commit_hook()      # refreshed: nothing new
    tooling.publish("two")
    assert "hook one" in tooling.commit_hook()      # within the hour
    tooling.an_hour_later()
    assert "hook two" in tooling.commit_hook()


def test_a_failed_update_says_why_and_is_tried_again_at_once(tooling):
    tooling.an_hour_later()
    tooling.publish("two")
    lock = tooling.copy / ".git" / "index.lock"     # the fetch works, the update cannot
    lock.write_text("")
    out = tooling.commit_hook()
    assert "hook one" in out and "could not refresh" in out and "index.lock" in out
    lock.unlink()
    assert "hook two" in tooling.commit_hook()


def test_it_follows_a_rewritten_history(tooling):
    tooling.publish("two", "--amend")               # no shared commit with the copy
    tooling.an_hour_later()
    out = tooling.commit_hook()
    assert "hook two" in out and "could not refresh" not in out


def test_an_unreachable_exec_fn_does_not_block_a_commit(tooling):
    tooling.an_hour_later()
    tooling.origin.rename(tooling.origin.with_name("gone"))
    out = tooling.commit_hook()
    assert "hook one" in out and "could not refresh" in out


def test_a_linked_checkout_is_never_moved(tooling, tmp_path):
    other = tmp_path / "other"
    tooling.copy.rename(other)
    tooling.copy.symlink_to(other)
    head = _git(other, "rev-parse", "HEAD")
    tooling.publish("two")
    tooling.an_hour_later()
    assert "hook one" in tooling.commit_hook()
    assert _git(other, "rev-parse", "HEAD") == head
