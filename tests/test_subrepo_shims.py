"""exec-fn owns every lint, hook and check; a sub repo carries only the shim and
the push check (ARCHITECTURE.md §1e). These pin the things that make that true:

1. each shimmed sub repo's scripts/pre-commit is a VERBATIM copy of
   scripts/subrepo-pre-commit (a drifted copy is a second methodology);
2. each one gitignores .exec-fn/, where a standalone clone pulls the tooling;
3. every path in scripts/tooling-paths.txt exists here -- a lint that reads a
   file not on the list fails only in a standalone clone, far from this repo;
4. each sub repo's scripts/pre-push is a VERBATIM, executable copy of
   scripts/pre-push, and that hook hands the push to public-leak-check.
"""
import hashlib
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SHIM = ROOT / "scripts" / "subrepo-pre-commit"
SHIMMED = ["apps/spire", "apps/noodle", "claude-box"]
# spire ships from its own worktrees, so a changed shim reaches it with its next
# ship. Until then the version before this one (its sha256) passes there too.
SPIRE_PREVIOUS_SHIM = "2aaa56b874ea7988809c73f9e563b4473aa8a99938833e33d523e6faac133c76"
PUSH_HOOK = ROOT / "scripts" / "pre-push"
# The PUBLIC sub repos must carry the push check. spire is private (the check
# gates only a public remote) and gets its copy with its next ship; from then on
# the copy is pinned like the others.
PUSH_HOOK_REQUIRED = ["apps/noodle", "claude-box"]


def _repo(rel):
    d = ROOT / rel
    if not (d / ".git").exists():
        pytest.skip(f"{rel} not initialised (git submodule update --init)")
    return d


@pytest.mark.parametrize("rel", SHIMMED)
def test_shim_is_the_canonical_copy(rel):
    copy = _repo(rel) / "scripts" / "pre-commit"
    assert copy.is_file(), f"{rel} has no scripts/pre-commit shim"
    if rel == "apps/spire" and hashlib.sha256(copy.read_bytes()).hexdigest() == SPIRE_PREVIOUS_SHIM:
        return
    assert copy.read_bytes() == SHIM.read_bytes(), (
        f"{rel}/scripts/pre-commit drifted from exec-fn scripts/subrepo-pre-commit "
        "-- copy it over verbatim; checks belong in exec-fn's scripts/pre-commit")


@pytest.mark.parametrize("rel", SHIMMED)
def test_tooling_copy_is_gitignored(rel):
    ignore = (_repo(rel) / ".gitignore").read_text().split()
    # Without the trailing slash too: a repo whose .exec-fn is a SYMLINK into the
    # parent (spire's peer worktrees) needs `/.exec-fn`, since `dir/` only
    # matches a real directory.
    ok = {"/.exec-fn/", ".exec-fn/", "/.exec-fn", ".exec-fn"}
    assert ok & set(ignore), f"{rel}/.gitignore lacks /.exec-fn"


def test_tooling_paths_exist():
    lines = (ROOT / "scripts" / "tooling-paths.txt").read_text().splitlines()
    paths = [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
    assert paths
    missing = [p for p in paths if not (ROOT / p.lstrip("/")).exists()]
    assert not missing, f"tooling-paths.txt names files exec-fn does not have: {missing}"


@pytest.mark.parametrize("rel", SHIMMED)
def test_push_hook_is_the_canonical_copy(rel):
    copy = _repo(rel) / "scripts" / "pre-push"
    if not copy.exists() and rel not in PUSH_HOOK_REQUIRED:
        pytest.skip(f"{rel} has no scripts/pre-push yet")
    assert copy.is_file(), f"{rel} has no scripts/pre-push -- copy exec-fn's over verbatim"
    assert copy.read_bytes() == PUSH_HOOK.read_bytes(), (
        f"{rel}/scripts/pre-push drifted from exec-fn scripts/pre-push -- copy it over verbatim")
    assert os.access(copy, os.X_OK), f"{rel}/scripts/pre-push is not executable: git skips it"


def _push_hook(tmp_path, checker=None):
    """Run scripts/pre-push with an empty HOME and a bare PATH; `checker` is the
    body of a fake ~/bin/public-leak-check (None = the host has none)."""
    home = tmp_path / "home"
    (home / "bin").mkdir(parents=True)
    if checker is not None:
        fake = home / "bin" / "public-leak-check"
        fake.write_text(checker)
        fake.chmod(0o755)
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
    out = subprocess.run(["bash", str(PUSH_HOOK), "origin", "git@example.com:o/r.git"],
                         env=env, input="", capture_output=True, text=True, timeout=30)
    return out, home


def test_push_hook_hands_the_push_to_the_checker(tmp_path):
    # Found in ~/bin although ~/bin is not on PATH (a hook's shell has none), given
    # the remote name and URL, and its verdict IS the hook's: a refusal blocks.
    out, home = _push_hook(tmp_path, '#!/bin/sh\necho "$@" > "$HOME/args"\nexit 7\n')
    assert (home / "args").read_text().split() == ["pre-push", "origin", "git@example.com:o/r.git"]
    assert out.returncode == 7


def test_push_hook_without_the_checker_warns_and_lets_the_push_through(tmp_path):
    out, _ = _push_hook(tmp_path)
    assert out.returncode == 0
    assert "public-leak-check not found" in out.stderr and "NOT" in out.stderr
