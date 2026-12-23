"""The image carries what it needs and nothing else: no app code, data or unused package.

api/Dockerfile, .dockerignore, scripts/deploy.sh and api/requirements.in must agree.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = (ROOT / "api/Dockerfile").read_text().replace("\\\n", " ")
COPIED = {src for args in re.findall(r"^(?:COPY|ADD) (.+)$", DOCKERFILE, re.M)
          for src in args.split()[:-1]}

# Needed without being imported by name.
NOT_IMPORTED = {"uvicorn", "watchfiles", "python-multipart", "google-auth-httplib2"}
MODULE = {"discord.py": "discord", "google-api-python-client": "googleapiclient",
          "google-auth-oauthlib": "google_auth_oauthlib"}


def test_the_image_copies_only_single_files_it_reads():
    assert COPIED == {"api/requirements.txt", "api/exec-fn.cron", "api/entrypoint.sh",
                      "api/worker-watchdog.sh"}
    assert all((ROOT / src).is_file() for src in COPIED)


def test_the_build_context_holds_only_what_is_copied():
    rules = [ln for ln in (ROOT / ".dockerignore").read_text().splitlines()
             if ln and not ln.startswith("#")]
    assert rules[0] == "*"
    assert {r.removeprefix("!") for r in rules[1:]} == COPIED
    assert all(r.startswith("!") for r in rules[1:])


def test_a_changed_image_input_makes_the_deploy_rebuild():
    build = " ".join(re.findall(r'build="(.*)"', (ROOT / "scripts/deploy.sh").read_text()))
    assert COPIED | {"api/Dockerfile"} <= set(build.split())


def test_installs_leave_no_cache_or_extras():
    assert "--no-install-recommends" in DOCKERFILE
    assert "--no-cache-dir" in DOCKERFILE


def _direct():
    lines = (ROOT / "api/requirements.in").read_text().splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")]


def test_every_direct_dependency_is_imported():
    apps = list(ROOT.glob("apps/*/api"))
    files = [p for d in [ROOT / "api", *apps] for p in d.rglob("*.py")]
    imported = {m for p in files
                for m in re.findall(r"^\s*(?:from|import)\s+(\w+)", p.read_text(), re.M)}
    unused = {d for d in _direct() if d not in NOT_IMPORTED and MODULE.get(d, d) not in imported}
    if not apps and unused == {"cryptography"}:
        pytest.skip("the app submodules are not checked out; only noodle imports cryptography")
    assert not unused, f"in api/requirements.in but imported nowhere: {sorted(unused)}"


def test_every_direct_dependency_is_locked():
    lock = (ROOT / "api/requirements.txt").read_text()
    for dep in _direct():
        assert re.search(rf"^{re.escape(dep)}==", lock, re.M | re.I), f"{dep} is not in the lock"
