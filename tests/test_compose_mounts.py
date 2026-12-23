"""The api container can write its data folder and nothing else in the repo.

It runs as root, and the deploy user (who has sudo) runs files from these trees on the host: git
hooks in apps/*, api/ through pytest. A writable mount would be a way from the app to root.
"""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = (ROOT / "docker-compose.yml").read_text()
# (source, target, options) of every repo folder bound into a container
BINDS = re.findall(r"^\s+- (\./[^:\s]+):(/[^:\s]+)(?::(\S+))?\s*$", COMPOSE, re.M)


def test_only_the_data_folder_is_writable():
    assert ("./api", "/app") in {(src, dst) for src, dst, _ in BINDS}   # the parse found them
    writable = {src for src, _, opts in BINDS if "ro" not in opts.split(",")}
    assert writable == {"./api/data"}


def test_compiled_modules_have_a_writable_home():
    assert "- PYTHONPYCACHEPREFIX=/tmp/" in COMPOSE


def test_every_mount_point_inside_the_read_only_app_exists_or_is_made():
    """Docker cannot create a mount point in a read-only tree: the container would not start."""
    targets = re.findall(r"^\s+- [^#\s]+:/app/([^:\s]+)(?::ro)?\s*$", COMPOSE, re.M)
    assert {"data", "static", "host-logs"} <= set(targets)
    folders = re.search(r"mkdir -p \$\{REPO_DIR\}/api/\{(\S+)\}",
                        (ROOT / "bootstrap.sh").read_text())
    made = set(folders.group(1).split(",")) if folders else set()
    for target in targets:
        tracked = subprocess.run(["git", "ls-files", f"api/{target}"], cwd=ROOT,
                                 capture_output=True, text=True, check=True).stdout
        assert tracked or target in made, f"bootstrap.sh does not make api/{target}"
