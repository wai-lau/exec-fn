"""The /mtg conversation log (mtg/routes.py): one file per session, shown on /debug."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

from mtg import routes  # noqa: E402


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(routes, "_SESSIONS_DIR", tmp_path)
    return tmp_path


def _said(folder):
    [path] = folder.glob("*.json")
    session = json.loads(path.read_text())
    assert session["id"] == "mtg_1" and session["started_at"]
    return [(e["user"], e["assistant"]) for e in session["exchanges"]]


def test_a_session_collects_its_exchanges(folder):
    routes._append_exchange("mtg_1", "What is ward?", "A tax.")
    routes._append_exchange("mtg_1", "And trample?", "Excess damage.")
    assert _said(folder) == [("What is ward?", "A tax."), ("And trample?", "Excess damage.")]
    assert [p.name for p in folder.iterdir()] == ["mtg_1.json"]


@pytest.mark.parametrize("damaged", ['{"id": "mtg_1", "exch', "[]"])
def test_a_damaged_session_is_set_aside_and_a_new_one_starts(folder, damaged):
    (folder / "mtg_1.json").write_text(damaged)
    routes._append_exchange("mtg_1", "Hi", "Hello.")
    assert _said(folder) == [("Hi", "Hello.")]
    [kept] = folder.glob("*.unreadable-*")
    assert kept.read_text() == damaged
