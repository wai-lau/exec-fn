"""Everything here that launches WebKit turns core dumps off first (scripts/no_core_dumps.py)."""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_the_suite_and_what_it_starts_have_dumps_off():
    limits = subprocess.run(["cat", "/proc/self/limits"], capture_output=True, text=True).stdout
    if not limits:
        pytest.skip("no /proc on this system")
    soft = re.search(r"Max core file size\s+(\S+)", limits).group(1)
    assert soft == "1"      # not 0: a piped dump (WSL) ignores a limit of 0


def test_every_webkit_launcher_turns_dumps_off():
    files = [ROOT / "conftest.py", *(ROOT / "scripts").glob("*.py")]
    launchers = [f for f in files if "webkit.launch(" in f.read_text()]
    assert len(launchers) >= 3
    call = re.compile(r"^ *no_core_dumps\(\)", re.M)
    missing = [f.name for f in launchers if not call.search(f.read_text())]
    assert not missing, f"launches WebKit with core dumps on: {missing}"
