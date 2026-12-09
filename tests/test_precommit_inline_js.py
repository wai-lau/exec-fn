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


def _run(tmp_path, js):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "api/templates").mkdir(parents=True)
    shutil.copy(HOOK, repo / "scripts/pre-commit")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git[:3] + ["init", "-q"], check=True)
    # The hook copy is committed first, so only the template is staged (its lines are short).
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "--no-verify", "-m", "hook"], check=True)
    (repo / "api/templates/page.html").write_text(f"<html><script>{js}</script></html>\n")
    subprocess.run(git + ["add", "-A"], check=True)
    env = dict(os.environ, HOME=str(tmp_path))   # no ~/bin/line-length-check: a warning only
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
