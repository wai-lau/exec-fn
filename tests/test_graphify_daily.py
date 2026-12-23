"""scripts/graphify-daily.sh: an unchanged night is quiet; a missing graph.html still fails.

The rebuild is a stub that prints what graphify prints, so this needs no graphify install.
"""
import datetime
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts/graphify-daily.sh"


def _run(tmp_path, stub_body, graph_html=True):
    repo = tmp_path / "repo"
    (repo / "graphify-out").mkdir(parents=True, exist_ok=True)
    if graph_html:
        html = repo / "graphify-out/graph.html"
        html.write_text("<html>old</html>")
        os.utime(html, (1, 1))   # written long before this run
    py = tmp_path / "py"
    py.write_text("#!/bin/sh\n" + stub_body)
    py.chmod(0o755)
    # No GIT_* from a calling hook: they would point any git the script runs at the real repo.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env = dict(env, GRAPHIFY_DAILY_REPO=str(repo), GRAPHIFY_DAILY_PY=str(py),
               GRAPHIFY_DAILY_LOCK=str(tmp_path / "lock"),
               GRAPHIFY_DAILY_LOG_DIR=str(tmp_path / "logs"))
    rc = subprocess.run(["bash", str(SCRIPT)], env=env, cwd=tmp_path).returncode
    log = next((tmp_path / "logs").glob("*__graphify.log")).read_text()
    assert not (repo / "api/data/cron").exists()   # nothing in the container-writable dir
    return rc, log


def test_unchanged_night_is_not_a_failure(tmp_path):
    rc, log = _run(tmp_path, "echo '[graphify watch] No code-graph topology changes detected;"
                             " outputs left untouched.'\necho '[graphify daily] rebuilt in 40s'\n")
    assert rc == 0
    assert "FAILED" not in log
    assert "no code-graph changes since the last rebuild" in log


def test_a_rebuild_that_wrote_no_graph_still_fails(tmp_path):
    rc, log = _run(tmp_path, "echo 'Rebuilt: 9000 nodes'\necho 'Skipped graph.html'\n")
    assert rc == 1
    assert "FAILED: this run wrote no graphify-out/graph.html" in log


def test_unchanged_claim_without_any_graph_still_fails(tmp_path):
    rc, log = _run(tmp_path, "echo 'No code-graph topology changes detected'\n", graph_html=False)
    assert rc == 1
    assert "FAILED" in log


def _day(ago):
    return (datetime.date.today() - datetime.timedelta(days=ago)).isoformat()


def _backups(tmp_path):
    """graphify-out before a run: what must go, and look-alikes that must not."""
    out = tmp_path / "repo/graphify-out"
    keep = [_day(0), _day(29), "cache", "2020-01-01-mine", "x2020-01-01", "2020-99-99", "2020-01"]
    for name in [_day(31), _day(400), *keep]:
        (out / name).mkdir(parents=True)
        (out / name / "graph.json").write_text("{}")
    (out / "2020-02-02").mkdir()                       # a date, but no graph in it
    (out / "2020-02-02/notes.txt").write_text("mine")
    (out / "2020-03-03").write_text("a file")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "graph.json").write_text("{}")
    (out / "2020-04-04").symlink_to(elsewhere)
    return out, elsewhere, {*keep, "2020-02-02", "2020-03-03", "2020-04-04"}


REBUILT = "echo 'Rebuilt: 10 nodes'\necho '<html>new</html>' > graphify-out/graph.html\n"


def test_backups_older_than_30_days_go_and_nothing_else(tmp_path):
    out, elsewhere, keep = _backups(tmp_path)
    rc, log = _run(tmp_path, REBUILT)
    assert rc == 0
    assert {p.name for p in out.iterdir()} - {"graph.html", ".graph.html.prev"} == keep
    assert (elsewhere / "graph.json").exists()
    assert "removed 2 graph backups" in log


def test_a_failed_rebuild_removes_no_backup(tmp_path):
    out, _, keep = _backups(tmp_path)
    rc, _ = _run(tmp_path, "echo 'Skipped graph.html'\n")
    assert rc == 1
    assert {_day(31), _day(400), *keep} <= {p.name for p in out.iterdir()}
