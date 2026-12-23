"""The host-root jobs never run or write anything a container can change.

The api container mounts api/data read-write (api/ too, until 2026-12-22) and runs as root.
A root cron that ran
/exec-fn/api/scripts/... or appended to api/data/cron/... could be steered from inside the app
(item 18 of the 2026-12-08 audit). These pin the fix: the cron files run the copies that
scripts/host-jobs/install.sh puts in /usr/local/lib/exec-fn, and the logs go to /var/log/exec-fn.
"""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = "/usr/local/lib/exec-fn/"


def _cron_lines(text):
    return [ln for ln in text.splitlines() if re.match(r"^[\d*]", ln)]


def _volumes():
    """Every `- src:dst[:ro]` bind line in docker-compose.yml (no yaml dependency)."""
    text = (ROOT / "docker-compose.yml").read_text()
    return re.findall(r"^\s+- (\S+:/\S+)\s*$", text, re.M)


def _mount_sources():
    return ["/exec-fn/" + v.split(":")[0][2:].rstrip("/") for v in _volumes() if v.startswith("./")]


def _code(text):
    """A shell script without its comment lines."""
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))


CRONS = {
    "security": ROOT / "scripts/host-jobs/exec-fn-security.cron",
    "ccprobe": ROOT / "claude-box/exec-fn-ccprobe.cron",
}


def test_root_cron_lines_run_only_the_root_owned_copy():
    for name, path in CRONS.items():
        lines = _cron_lines(path.read_text())
        assert lines, name
        for ln in lines:
            cmd = ln.split(None, 6)[6]
            assert cmd.startswith(LIB), (name, cmd)
            for src in _mount_sources():
                assert src not in cmd, (name, src)


def test_root_scripts_write_outside_every_mount():
    for rel in ("scripts/host-jobs/run-security.sh", "scripts/cc-probe-daily.sh"):
        text = _code((ROOT / rel).read_text())
        assert "api/data/cron" not in text, rel
        assert "/var/log/exec-fn" in text, rel
    # The one write into api/data is the security output, replaced by rename (not followed).
    assert "SECURITY_OUT=/exec-fn/api/data/security.json" in (
        ROOT / "scripts/host-jobs/run-security.sh").read_text()


def test_graphify_logs_outside_every_writable_mount():
    """graphify-daily.sh runs as the deploy user, who has passwordless sudo, so its log must not
    sit where the container could plant a link either: its own deploy-user dir under the
    read-only host log mount, which /debug and the morning check still read."""
    text = _code((ROOT / "scripts/graphify-daily.sh").read_text())
    assert "data/cron" not in text
    default = r"\$\{GRAPHIFY_DAILY_LOG_DIR:-/var/log/exec-fn/graphify\}"
    assert re.search(r'^LOG_DIR="' + default + '"$', text, re.M)
    assert re.search(r'^LOG="\$LOG_DIR/', text, re.M)
    rw = [v.split(":")[0] for v in _volumes() if not v.endswith(":ro")]
    assert not any(src.startswith("/var/log") or "HOST_CRON_LOG_DIR" in src for src in rw)
    install = _code((ROOT / "scripts/host-jobs/install.sh").read_text())
    assert 'install -d -o "$(id -un)" -g "$(id -gn)" -m 0755 "$LOG/graphify"' in install
    assert '"graphify"' in (ROOT / "api/helpers.py").read_text()   # /debug + morning still see it


def test_installer_copies_from_git_objects_not_the_working_tree():
    text = _code((ROOT / "scripts/host-jobs/install.sh").read_text()).replace("\\\n", " ")
    installed = re.findall(r"^git .*show .*\| put (\d{4}) (\S+)", text, re.M)
    assert {d for _, d in installed} >= {
        '"$LIB/refresh.py"', '"$LIB/run-security.sh"', '"$LIB/cc-probe-daily.sh"',
        "/etc/cron.d/exec-fn-security", "/etc/cron.d/exec-fn-ccprobe"}
    assert all(not m.endswith(("2", "3", "6", "7")) for m, _ in installed)  # never other-writable
    assert re.search(r"chown root:root", text) and re.search(r"mv -f", text)


def test_deploy_runs_the_installer():
    assert "scripts/host-jobs/install.sh" in (ROOT / "scripts/deploy.sh").read_text()


def test_host_log_dir_is_mounted_read_only():
    assert any(v.endswith(":/app/host-logs:ro") for v in _volumes())
    assert "/exec-fn/api" in _mount_sources()


def test_scripts_parse():
    for rel in ("scripts/host-jobs/install.sh", "scripts/host-jobs/run-security.sh",
                "scripts/cc-probe-daily.sh", "scripts/graphify-daily.sh"):
        subprocess.run(["bash", "-n", str(ROOT / rel)], check=True)
