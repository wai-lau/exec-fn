"""The morning's three passes over the long-term notes: learn from the log, drop what is over,
merge the doubles. Each asks a model and then rewrites profile.json, which nothing can rebuild:
an odd answer must not empty it, and a note Exec adds meanwhile must stay. The model is faked.
"""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import anthropic  # noqa: E402
import helpers  # noqa: E402
import morning  # noqa: E402

NOTES = [{"date": "2026-01-01", "note": n} for n in ("likes tea", "likes tea a lot", "has a cat")]
LOG = [{"action": "moved", "title": "tea", "source": "rd", "from_col": "rd", "to_col": "hq"}]


@pytest.fixture
def notes(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({"notes": NOTES, "other": 1}))
    w = SimpleNamespace(path=path, answer="none", asked=[], during=lambda: None)

    class Client:
        def __init__(self):
            self.messages = self

        def create(self, **kw):
            w.asked.append(kw["messages"][0]["content"])
            w.during()
            return SimpleNamespace(content=[SimpleNamespace(text=w.answer)])
    monkeypatch.setattr(anthropic, "Anthropic", Client)
    w.saved = lambda: [n["note"] for n in json.loads(path.read_text())["notes"]]
    w.put = lambda *names: path.write_text(json.dumps({"notes": [
        *(n for n in NOTES if n["note"] in names),
        *({"date": "2026-02-02", "note": n} for n in names if n not in [o["note"] for o in NOTES])
    ]}))
    return w


def _learn(path):
    morning._morning_retrospective(LOG, path)


ALL = [n["note"] for n in NOTES]
PASSES = [(_learn, "walks at noon", [*ALL, "walks at noon"]),
          (morning._purge_stale_notes, "1", ["likes tea", "has a cat"]),
          (morning._dedupe_profile, '{"keep": [1, 2]}', ["likes tea a lot", "has a cat"])]


@pytest.mark.parametrize("run, answer, after", PASSES)
def test_what_the_model_says_is_done(notes, run, answer, after):
    notes.answer = answer
    run(notes.path)
    assert notes.saved() == after
    assert json.loads(notes.path.read_text())["other"] == 1
    assert all(n in notes.asked[0] for n in ALL)
    assert [p.name for p in notes.path.parent.iterdir()] == ["profile.json"]


@pytest.mark.parametrize("run, answer, after", PASSES)
def test_a_note_added_while_the_model_answers_is_kept(notes, run, answer, after):
    notes.answer = answer
    notes.during = lambda: notes.put(*ALL, "new one")
    run(notes.path)
    assert notes.saved() == [*after, "new one"]


@pytest.mark.parametrize("run, answer", [p[:2] for p in PASSES])
def test_a_note_removed_while_the_model_answers_stays_removed(notes, run, answer):
    notes.answer = answer
    notes.during = lambda: notes.put("likes tea a lot", "has a cat")
    run(notes.path)
    assert notes.saved() == ["likes tea a lot", "has a cat"]


@pytest.mark.parametrize("run, answer", [
    (_learn, "none"), (_learn, "  "),
    (morning._purge_stale_notes, "None"), (morning._purge_stale_notes, ""),
    (morning._purge_stale_notes, "notes one and two"), (morning._purge_stale_notes, "7"),
    (morning._dedupe_profile, '{"keep": []}'), (morning._dedupe_profile, '{"keep": ["1", "2"]}'),
    (morning._dedupe_profile, '{"keep": null}'), (morning._dedupe_profile, '{"drop": [0]}'),
    (morning._dedupe_profile, '{"keep": [0, 1'), (morning._dedupe_profile, "All are different."),
])
def test_an_answer_that_names_nothing_changes_nothing(notes, run, answer):
    notes.answer = answer
    run(notes.path)
    assert notes.saved() == ALL


def test_nothing_to_go_over_asks_nobody(notes):
    morning._morning_retrospective([], notes.path)
    notes.put("only one")
    morning._dedupe_profile(notes.path)
    notes.put()
    morning._purge_stale_notes(notes.path)
    assert notes.asked == []


def test_the_first_fact_makes_the_file(notes):
    notes.path.unlink()
    for run in (morning._purge_stale_notes, morning._dedupe_profile):
        run(notes.path)
    assert notes.asked == [] and not notes.path.exists()
    notes.answer = "walks at noon\n\n has a cat "
    _learn(notes.path)
    assert notes.saved() == ["walks at noon", "has a cat"]
