"""A rebuilt plan keeps what was done to the old one, and an Exec note keeps the notes
(temp board, fixed clock, no network)."""
import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")

import chat_tools  # noqa: E402
import helpers  # noqa: E402
import nudge  # noqa: E402
import nudge_deadlines  # noqa: E402
import nudge_llm  # noqa: E402
import nudge_loop  # noqa: E402
import scheduler  # noqa: E402


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_ACTIVITY_LOG", tmp_path / "activity_log.json")
    helpers._json_cache.clear()
    nudge_loop._nudge_retry_after.clear()

    class Board:
        def at(self, iso):
            now = datetime.fromisoformat(iso)
            for mod in (helpers, nudge, nudge_deadlines, scheduler):
                monkeypatch.setattr(mod, "_now_et", lambda: now)

        def put(self, *cards):
            helpers._save_rd({"columns": ["rd", "hq", "archives", "exile"], "cards": list(cards)})

        def card(self, cid="c1"):
            return helpers._find_card(helpers._load_rd(), cid)

    yield Board()
    helpers._json_cache.clear()


def card(**kw):
    return {"id": "c1", "title": "Made up", "column": "rd", "category": "Self", "order": 0, **kw}


def planned(**step1):
    n = nudge.default_nudge_state()
    n["graph"] = {"nodes": [{"id": "n1", "label": "Find the form", "done": False,
                             "est_min": 15, "depth": 0, **step1},
                            {"id": "n2", "label": "Fill it in", "done": False,
                             "est_min": 15, "depth": 0}],
                  "edges": [{"from": "n1", "to": "n2"}]}
    n["active_node"] = "n1"
    n["triage_pending"] = True
    return card(column="hq", scheduled_day="2027-03-01", estimated_time=30, nudge=n)


ANSWER = {"needs_update": True, "active_node": "n1", "edges": [], "nodes": [
    {"id": "n1", "label": "Find the form", "done": False, "est_min": 15},
    {"id": "n2", "label": "Fill it in", "done": False, "est_min": 15},
    {"id": "n3", "label": "Post it", "done": False, "est_min": 10}]}


def step(board, sid):
    return next(n for n in board.card()["nudge"]["graph"]["nodes"] if n["id"] == sid)


def run_triage(board, monkeypatch, answer):
    async def quiet(*a, **k):
        return None
    monkeypatch.setattr(nudge_loop, "push_to_monitor", quiet)
    monkeypatch.setattr(nudge_llm, "_json_call", answer)
    monkeypatch.setattr(nudge_llm, "_profile_text", lambda: "None.")
    asyncio.run(nudge_loop._run_triage("c1"))


def test_a_rebuilt_plan_keeps_a_done_step_done(board, monkeypatch):
    board.at("2027-03-01T09:00")
    board.put(planned(done=True))
    run_triage(board, monkeypatch, lambda *a, **k: ANSWER)
    assert step(board, "n1")["done"] is True


def test_a_rebuilt_plan_keeps_where_a_step_was_placed(board, monkeypatch):
    board.at("2027-03-01T09:00")
    board.put(planned(tl_offset=120))
    run_triage(board, monkeypatch, lambda *a, **k: ANSWER)
    assert step(board, "n1").get("tl_offset") == 120


def test_a_finished_plan_moves_on_to_an_open_step(board, monkeypatch):
    board.at("2027-03-01T09:00")
    board.put(planned(done=True))
    run_triage(board, monkeypatch, lambda *a, **k: ANSWER)     # the answer names n1 active
    assert board.card()["nudge"]["active_node"] == "n2"


def test_an_exec_note_does_not_erase_the_notes(board):
    board.at("2027-03-01T09:00")
    old = "Door code 4417.\n\nAsk for the blue folder."
    board.put(card(notes=old))

    def send(**fields):
        return chat_tools._handle_tool("update_card", {"id": "c1", **fields})

    refused = send(notes="2027-03-01: called them", title="Other")
    assert refused["missing"] == ["Door code 4417.", "Ask for the blue folder."]
    assert board.card()["notes"] == old and board.card()["title"] == "Made up"
    assert send(notes=old + "\n2027-03-01: called them")["ok"]
    assert board.card()["notes"].endswith("called them")
    assert send(notes="short", replace_notes=True)["ok"]
    assert board.card()["notes"] == "short"


def test_a_step_edited_while_the_model_thinks_survives(board, monkeypatch):
    board.at("2027-03-01T09:00")
    board.put(planned())

    def answer(*a, **k):
        rd = helpers._load_rd()
        rd["cards"][0]["nudge"]["graph"]["nodes"][1]["label"] = "Fill in page two only"
        helpers._save_rd(rd)
        return ANSWER

    run_triage(board, monkeypatch, answer)
    assert step(board, "n2")["label"] == "Fill in page two only"


def test_a_step_ticked_while_exec_rebuilds_stays_ticked(board, monkeypatch):
    board.at("2027-03-01T09:00")
    board.put(planned())

    def answer(*a, **k):
        rd = helpers._load_rd()
        rd["cards"][0]["nudge"]["graph"]["nodes"][0]["done"] = True
        helpers._save_rd(rd)
        return ANSWER

    monkeypatch.setattr(nudge_llm, "_json_call", answer)
    monkeypatch.setattr(nudge_llm, "_profile_text", lambda: "None.")
    chat_tools._handle_tool("decompose_task", {"id": "c1"})
    assert step(board, "n1")["done"] is True
