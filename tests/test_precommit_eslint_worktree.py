"""scripts/pre-commit lints an app's JS in a linked worktree of the app submodule.

git names no superproject for such a worktree, so the shim runs the tooling copy, which has no
node_modules, and eslint was skipped with a note: the 100-line function cap never ran there
(2026-12-26). Builds a scratch parent + submodule + worktree and runs the hook in the worktree.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(
    not (ROOT / "node_modules/.bin/eslint").exists(), reason="needs exec-fn's node_modules")

BIG = "function big() {\n" + "  sibling();\n" * 101 + "}\n"
SMALL = "function small() {\n  sibling();\n}\n"     # sibling: a global from another file


def _worktree(tmp_path, where):
    """parent/ (config + node_modules), its submodule parent/apps/game, and a linked worktree of
    the submodule at `where`, holding the hook as its tooling copy."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(HOME=str(tmp_path), GIT_CEILING_DIRECTORIES=str(tmp_path))

    def git(cwd, *args):
        subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       check=True, env=env, capture_output=True)

    parent, app, tree = tmp_path / "parent", tmp_path / "parent/apps/game", tmp_path / where
    app.mkdir(parents=True)
    shutil.copy(ROOT / "eslint.config.mjs", parent)
    (parent / "node_modules").symlink_to(ROOT / "node_modules")
    git(parent, "init", "-q")
    (parent / ".git/modules/apps").mkdir(parents=True)
    git(app, "init", "-q", f"--separate-git-dir={parent}/.git/modules/apps/game")
    (app / ".gitignore").write_text(".exec-fn/\n")
    git(app, "add", "-A")
    git(app, "commit", "-q", "-m", "base")
    git(app, "worktree", "add", "-q", str(tree))
    for line in (ROOT / "scripts/tooling-paths.txt").read_text().splitlines():
        if line.startswith("/"):            # what the shim pulls (scripts/subrepo-pre-commit)
            dst = tree / ".exec-fn" / line.strip("/")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / line.strip("/"), dst)
    (tree / "web").mkdir()

    def commit(js):
        (tree / "web/game.js").write_text(js)
        git(tree, "add", "-A")
        return subprocess.run(["bash", ".exec-fn/scripts/pre-commit"], cwd=tree, env=env,
                              capture_output=True, text=True)
    return commit


@pytest.mark.parametrize("where", ["elsewhere/tree", "parent/apps/game/.claude/worktrees/tree"])
def test_function_cap_holds_in_a_worktree(tmp_path, where):
    commit = _worktree(tmp_path, where)
    r = commit(BIG)
    assert "skipping eslint" not in r.stdout
    assert r.returncode != 0 and "max-lines-per-function" in r.stdout, r.stdout + r.stderr
    r = commit(SMALL)
    assert "JS errors found" not in r.stdout, r.stdout + r.stderr
