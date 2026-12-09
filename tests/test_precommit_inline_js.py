"""scripts/pre-commit blocks a template whose inline <script> does not parse.

The check piped `node --check` into sed with no pipefail, so its status was sed's and it never
blocked (2026-12-09 audit). Runs the hook in a scratch repo as a tooling-only copy (no
conftest.py there, so no test gates run).
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "scripts/pre-commit"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def _scratch_env(tmp_path):
    """os.environ without any GIT_* (run from a hook, GIT_DIR / GIT_INDEX_FILE name the REAL
    repo and every git call below would act on it), with HOME in tmp (no
    ~/bin/line-length-check: a warning only) and discovery fenced at tmp_path."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return dict(env, HOME=str(tmp_path), GIT_CEILING_DIRECTORIES=str(tmp_path))


def _run(tmp_path, js):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "api/templates").mkdir(parents=True)
    shutil.copy(HOOK, repo / "scripts/pre-commit")
    env = _scratch_env(tmp_path)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git[:3] + ["init", "-q"], check=True, env=env)
    # The hook copy is committed first, so only the template is staged (its lines are short).
    subprocess.run(git + ["add", "-A"], check=True, env=env)
    subprocess.run(git + ["commit", "-q", "--no-verify", "-m", "hook"], check=True, env=env)
    (repo / "api/templates/page.html").write_text(f"<html><script>{js}</script></html>\n")
    subprocess.run(git + ["add", "-A"], check=True, env=env)
    return subprocess.run(["bash", "scripts/pre-commit"], cwd=repo, env=env,
                          capture_output=True, text=True)


def test_broken_inline_js_blocks(tmp_path):
    r = _run(tmp_path, "let x = ;")
    assert r.returncode != 0
    assert "JS syntax errors found" in r.stdout
    assert "page.html" in r.stdout + r.stderr


def test_valid_inline_js_passes_that_gate(tmp_path):
    r = _run(tmp_path, "let x = 1;")
    assert "JS syntax errors found" not in r.stdout


def _snapshot(git_dir):
    """Everything the scratch run could have changed in a repo: config, HEAD, refs, index."""
    files = ["config", "HEAD", "index"] + [str(p.relative_to(git_dir))
                                          for p in (git_dir / "refs").rglob("*") if p.is_file()]
    return {f: (git_dir / f).read_bytes() for f in files if (git_dir / f).exists()}


@pytest.mark.parametrize("names", [
    ("GIT_DIR", "GIT_INDEX_FILE"),                       # what a hook in a worktree exports
    ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_COMMON_DIR"),
])
def test_hook_variables_never_reach_the_real_repo(tmp_path, monkeypatch, names):
    """Regression (2026-12-09): run as a hook's child, the scratch git calls inherited GIT_DIR and
    GIT_INDEX_FILE, set core.bare=true in the real repo and committed a near-empty tree to it.
    Point every hook variable at a decoy repo; the decoy must come out byte-identical."""
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    g = ["git", "-C", str(decoy), "-c", "user.name=d", "-c", "user.email=d@d"]
    subprocess.run(g[:3] + ["init", "-q"], check=True, env=clean)
    (decoy / "keep.txt").write_text("keep\n")
    subprocess.run(g + ["add", "-A"], check=True, env=clean)
    subprocess.run(g + ["commit", "-q", "--no-verify", "-m", "decoy"], check=True, env=clean)
    before = _snapshot(decoy / ".git")
    decoy_env = {"GIT_DIR": decoy / ".git", "GIT_INDEX_FILE": decoy / ".git/index",
                 "GIT_WORK_TREE": decoy, "GIT_COMMON_DIR": decoy / ".git"}
    for name in names:
        monkeypatch.setenv(name, str(decoy_env[name]))
    work = tmp_path / "work"
    work.mkdir()
    try:
        r = _run(work, "let x = ;")
    finally:   # checked first, even when a leaked variable makes the scratch git calls fail
        assert _snapshot(decoy / ".git") == before, "a scratch git call wrote to the decoy repo"
    assert r.returncode != 0 and "JS syntax errors found" in r.stdout   # it ran for real
    assert (work / "repo/.git/config").exists()            # the scratch repo got the writes
