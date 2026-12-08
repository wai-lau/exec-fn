"""What the prompts say about the owner comes from a file in the gcal-auth volume.

The wording is personal, so it is not in the repo (api/owner_note.py). A missing
or broken file must not break a prompt: every key falls back to a neutral default.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import chat  # noqa: E402
import nudge_llm  # noqa: E402
import owner_note  # noqa: E402

IDENTITY = "Your name is Exec. You are Wai's personal AI planning assistant."


def _write(tmp_path, monkeypatch, text):
    path = tmp_path / "owner.json"
    path.write_text(text)
    monkeypatch.setattr(owner_note, "OWNER_NOTE_PATH", path)


def test_missing_file_reads_the_neutral_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(owner_note, "OWNER_NOTE_PATH", tmp_path / "owner.json")
    assert owner_note.owner_text("assistant") == "planning assistant"
    assert owner_note.identity_line("about_short") == IDENTITY + "\n"
    assert owner_note.identity_line("about") == (
        IDENTITY + " Wai uses this tool daily for executive function.\n")


def test_file_supplies_the_wording(tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, json.dumps({
        "about": "Wai keeps bees.", "about_short": "Bees.", "assistant": "beekeeping assistant"}))
    assert owner_note.identity_line("about") == IDENTITY + " Wai keeps bees.\n"
    assert owner_note.identity_line("about_short") == IDENTITY + " Bees.\n"
    assert owner_note.owner_text("assistant") == "beekeeping assistant"


@pytest.mark.parametrize("text", ["{not json", "[1, 2]", '{"assistant": "  "}', '{"assistant": 7}'])
def test_broken_file_or_blank_value_falls_back(tmp_path, monkeypatch, text):
    _write(tmp_path, monkeypatch, text)
    assert owner_note.owner_text("assistant") == "planning assistant"
    assert owner_note.identity_line("about_short") == IDENTITY + "\n"


def test_chat_prompt_opens_with_the_identity_line():
    assert chat._CHAT_STATIC_PREFIX.startswith(owner_note.identity_line("about"))


class _Stop(Exception):
    pass


@pytest.mark.parametrize("call", [nudge_llm.decompose_sync, nudge_llm.triage_sync])
def test_nudge_prompts_name_the_assistant_from_the_file(tmp_path, monkeypatch, call):
    _write(tmp_path, monkeypatch, json.dumps({"assistant": "beekeeping assistant"}))
    seen = []

    def capture(system, user, max_tokens=700):
        seen.append(system)
        raise _Stop

    monkeypatch.setattr(nudge_llm, "_json_call", capture)
    with pytest.raises(_Stop):
        call({"id": "c1", "title": "Call the vet", "column": "hq"})
    assert seen[0].startswith("You are Exec, Wai's beekeeping assistant. ")
