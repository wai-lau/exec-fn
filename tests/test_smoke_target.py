"""Which running copy of the site the suite tests: SMOKE_BASE_URL, else .env's, else port 8080."""
from pathlib import Path

import pytest

import conftest

HOOK = Path(__file__).resolve().parent.parent / "scripts" / "pre-commit"


@pytest.mark.parametrize("shell, dotenv, target", [
    (None, None, "http://localhost:8080"),
    (None, "http://localhost:18080", "http://localhost:18080"),
    ("http://10.0.0.1:8080", "http://localhost:18080", "http://10.0.0.1:8080"),
    ("", "http://localhost:18080", "http://localhost:18080"),
])
def test_the_shell_wins_then_dotenv_then_8080(monkeypatch, tmp_path, shell, dotenv, target):
    env = tmp_path / ".env"
    env.write_text(f"API_KEY=made-up\nSMOKE_BASE_URL={dotenv}\n" if dotenv else "API_KEY=made-up\n")
    monkeypatch.setattr(conftest, "_ENV_FILE", env)
    monkeypatch.delenv("SMOKE_BASE_URL", raising=False)
    if shell is not None:
        monkeypatch.setenv("SMOKE_BASE_URL", shell)
    assert conftest.smoke_target() == target


def test_the_hook_leaves_the_choice_to_the_suite():
    """It named port 8080 itself, so a computer whose copy is elsewhere tested another site."""
    assert "localhost:8080" not in HOOK.read_text()
