"""PATCH /api/rd end to end on a temp board: what a save writes, logs and answers."""
import asyncio
import json
import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")

import chat_tools  # noqa: E402
import helpers  # noqa: E402
import nudge  # noqa: E402
import routes_api  # noqa: E402


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_ACTIVITY_LOG", tmp_path / "activity_log.json")
    helpers._json_cache.clear()

    class Board:
        monitor_calls = 0

        def put(self, *cards):
            helpers._save_rd({"columns": ["rd", "hq", "archives", "exile"], "cards": list(cards)})

        def save(self, *cards):
            class Request:
                async def json(self):
                    return {"cards": list(cards)}
            return asyncio.run(routes_api.api_rd_patch(Request()))

        def cards(self):
            return {c["id"]: c for c in json.loads((tmp_path / "rd.json").read_text())["cards"]}

        def log(self):
            return [{k: v for k, v in e.items() if k != "ts"} for e in helpers.read_activity_log()]

    b = Board()

    def monitor():
        b.monitor_calls += 1
    monkeypatch.setattr(routes_api, "schedule_monitor", monitor)
    yield b
    helpers._json_cache.clear()


def card(card_id, **fields):
    return {"id": card_id, "title": card_id.upper(), "column": "rd", **fields}


def steps(*done):
    nodes = [{"id": f"n{i}", "label": f"step {i}", "done": d, "depth": 0, "est_min": 20}
             for i, d in enumerate(done, 1)]
    return {**nudge.default_nudge_state(), "stage": "nudging",
            "graph": {"nodes": nodes, "edges": []}}


def test_a_new_card_is_saved_beside_the_others_and_logged(board):
    board.put(card("a"), card("b"))
    assert board.save(card("c", column="hq")) == {"ok": True}
    assert set(board.cards()) == {"a", "b", "c"}
    assert board.log() == [{"action": "created", "title": "C", "source": "rd", "id": "c",
                            "column": "hq", "is_reminder": False}]


def test_a_save_that_changes_nothing_logs_nothing(board):
    board.put(card("a"), card("b"))
    assert board.save(card("a")) == {"ok": True}
    assert board.log() == [] and board.monitor_calls == 0


def test_finishing_a_card_logs_the_move_and_wakes_the_monitor(board):
    board.put(card("a", column="hq", category="Self"), card("b"))
    board.save({"id": "a", "column": "archives"})
    assert board.log() == [{"action": "moved", "title": "A", "source": "rd", "id": "a",
                            "from_col": "hq", "to_col": "archives", "is_reminder": False,
                            "category": "Self"}]
    assert board.monitor_calls == 1


@pytest.mark.parametrize("change", [{"notes": "new"}, {"title": "New"}, {"current_page": 40}])
def test_each_edited_field_is_logged_as_one_update(board, change):
    board.put(card("a", is_book=True, total_pages=300, current_page=10, notes="old"))
    board.save({"id": "a", **change})
    [entry] = board.log()
    assert entry["action"] == "updated" and entry["id"] == "a"
    assert entry["current_page"] == change.get("current_page", 10) and entry["total_pages"] == 300


def test_a_repeating_card_comes_back_once_and_only_when_it_is_finished(board):
    due = helpers._now_et().date() + timedelta(days=3)
    following = (due + timedelta(days=7)).isoformat()
    board.put(card("a", column="hq", recur_type="week", due_date=due.isoformat()),
              card("done", column="archives", recur_type="week", due_date="2026-11-03"))
    board.save({"id": "a", "notes": "still open"}, {"id": "done", "notes": "a word added later"})
    assert set(board.cards()) == {"a", "done"}
    board.save({"id": "a", "column": "archives"})
    cards = board.cards()
    [new] = set(cards) - {"a", "done"}
    assert cards[new]["due_date"] == following and cards[new]["column"] != "archives"
    assert [e["next_due"] for e in board.log() if e["action"] == "revived"] == [following]
    board.save({"id": "a", "notes": "again"})
    assert set(board.cards()) == set(cards)


def test_only_a_newly_finished_step_is_logged_with_what_is_left(board):
    board.put(card("a", column="hq", nudge=steps(True, False, False)))
    board.save({"id": "a", "nudge": steps(True, True, False)})
    [entry] = [e for e in board.log() if e["action"] == "advanced"]
    assert (entry["node_id"], entry["step"], entry["remaining"]) == ("n2", "step 2", 1)


@pytest.mark.parametrize("change", [{"notes": "it moved online"}, {"title": "Another thing"}])
def test_new_words_on_a_card_with_a_plan_ask_for_the_plan_to_be_checked(board, change):
    board.put(card("plain"), card("a", column="hq", nudge=steps(False, False)),
              card("b", column="hq", nudge=steps(False)))
    board.save({"id": "plain", "notes": "x"}, {"id": "a", **change})
    cards = board.cards()
    assert cards["a"]["nudge"]["triage_pending"] is True
    assert cards["b"]["nudge"]["triage_pending"] is False and "nudge" not in cards["plain"]


def test_a_new_due_time_moves_the_steps_deadlines_in_the_same_save(board):
    board.put(card("plain", column="hq"),
              card("a", column="hq", scheduled_day="2026-12-01", dir_start_min=600,
                   estimated_time=60, nudge=steps(False, False)))
    board.save({"id": "a", "dir_start_min": 600})
    before = [n["deadline"] for n in board.cards()["a"]["nudge"]["graph"]["nodes"]]
    board.save({"id": "a", "dir_start_min": 720})
    after = [n["deadline"] for n in board.cards()["a"]["nudge"]["graph"]["nodes"]]
    assert all(before) and all(b < a for b, a in zip(before, after, strict=True))


def test_a_new_date_moves_the_card_to_that_day(board):
    today = helpers._now_et().date()
    first, second = ((today + timedelta(days=d)).isoformat() for d in (2, 4))
    board.put(card("a", column="hq", due_date=first, scheduled_day=first, dir_start_min=600,
                   estimated_time=30))
    board.save({"id": "a", "due_date": second})
    assert board.cards()["a"]["scheduled_day"] == second


def test_exec_puts_a_new_card_on_top_and_logs_it_as_its_own(board):
    board.put(card("a", order=-3), card("b", order=5), card("other", column="hq", order=-9))
    out = chat_tools._tool_create_card({"title": "Buy milk", "due_date": ""})
    new = board.cards()[out["id"]]
    assert out == {"ok": True, "id": new["id"], "title": "Buy milk"}
    assert (new["order"], new["column"], new["due_date"], new["prep_time"]) == (-4, "rd", None, 0)
    assert new["estimated_time"] == helpers._DEFAULT_MINUTES and "is_reminder" not in new
    assert board.log() == [{"action": "created", "title": "Buy milk", "source": "Exec",
                            "column": "rd"}]


def test_an_edit_to_a_deleted_card_does_not_bring_back_a_broken_one(board):
    board.put(card("a"))
    with pytest.raises(routes_api.HTTPException) as gone:
        board.save({"id": "dead", "notes": "typed"})
    assert gone.value.status_code == 410
    board.save({"id": "dead", "order": 1}, {"id": "a", "order": 4})   # a drag past it still saves
    assert set(board.cards()) == {"a"} and board.cards()["a"]["order"] == 4
