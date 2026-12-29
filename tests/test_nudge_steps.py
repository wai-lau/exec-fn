"""The nudge loop follows the plan: one nudge per step, on the day the card is planned for.

Unit tests on a temp board with a fixed clock: no live app, no model calls.
"""
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import card_schedule  # noqa: E402
import chat_tools  # noqa: E402
import helpers  # noqa: E402
import nudge  # noqa: E402
import nudge_deadlines  # noqa: E402
import nudge_loop  # noqa: E402
import routes_api  # noqa: E402
import routes_cc  # noqa: E402
import scheduler  # noqa: E402

DAY, NEXT_DAY = "2026-12-01", "2026-12-03"


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Set the clock with board.at("2026-12-01T10:00"); write cards with board.put(...)."""
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_ACTIVITY_LOG", tmp_path / "activity_log.json")
    monkeypatch.setattr(routes_api, "schedule_monitor", lambda *a, **k: None)
    nudge_loop._nudge_retry_after.clear()
    helpers._json_cache.clear()

    class Board:
        def at(self, iso):
            now = datetime.fromisoformat(iso)
            for mod in (helpers, nudge, nudge_deadlines, scheduler):
                monkeypatch.setattr(mod, "_now_et", lambda: now)

        def put(self, *cards):
            helpers._save_rd({"columns": ["rd", "hq", "archives", "exile"], "cards": list(cards)})

        def card(self, card_id="c1"):
            return helpers._find_card(helpers._load_rd(), card_id)

        def tap(self, step, done=True, card_id="c1"):
            """The PATCH a tap on a timeline step sends (web/hq-groups.js persistLayout)."""
            card = self.card(card_id)
            next(n for n in card["nudge"]["graph"]["nodes"] if n["id"] == step)["done"] = done

            class Request:
                async def json(self):
                    return {"cards": [card]}
            asyncio.run(routes_api.api_rd_patch(Request()))
            return self.card(card_id)

    b = Board()
    b.at(f"{DAY}T09:00")
    yield b
    helpers._json_cache.clear()


def plan(card_id="c1", day=DAY, **state):
    """A 60-minute card at 10:00 with three 20-minute steps, n1 active."""
    steps = [{"id": i, "label": i, "done": False, "depth": 0, "est_min": 20}
             for i in ("n1", "n2", "n3")]
    n = {**nudge.default_nudge_state(), "active_node": "n1", "graph": {
        "nodes": steps, "edges": [{"from": "n1", "to": "n2"}, {"from": "n2", "to": "n3"}]}}
    n.update(state)
    return {"id": card_id, "title": card_id, "column": "hq", "estimated_time": 60, "prep_time": 0,
            "scheduled_day": day, "dir_start_min": 600, "order": 0, "nudge": n}


def test_a_step_tapped_early_moves_the_first_nudge_to_the_next_step(board):
    board.put(plan())
    nudge_loop._scan_due_nudges()
    n = board.tap("n1")["nudge"]
    assert (n["active_node"], n["stage"]) == ("n2", "nudging")
    board.at(f"{DAY}T10:00")
    assert nudge_loop._scan_due_nudges() == []          # step 1's slot: already done
    board.at(f"{DAY}T10:20")
    assert nudge_loop._scan_due_nudges() == ["c1"]      # step 2's slot


def test_a_step_tapped_after_its_nudge_arms_the_next_one(board):
    board.at(f"{DAY}T10:05")
    board.put(plan(stage="awaiting", awaiting_reply=True, last_nudge_at=f"{DAY}T10:00:00"))
    n = board.tap("n1")["nudge"]
    assert (n["active_node"], n["stage"], n["awaiting_reply"]) == ("n2", "nudging", False)
    assert n["next_nudge_at"] == f"{DAY}T12:41:00"      # one window: 60 min x 2.6
    board.at(f"{DAY}T12:41")
    assert nudge_loop._scan_due_nudges() == ["c1"]


def test_the_last_step_tapped_ends_the_loop_and_untapping_resumes_it(board):
    card = plan(stage="nudging")
    for node in card["nudge"]["graph"]["nodes"][:2]:
        node["done"] = True
    board.put(card)
    n = board.tap("n3")["nudge"]
    assert (n["active_node"], n["stage"], n["next_nudge_at"]) == (None, "resolved", None)
    n = board.tap("n3", done=False)["nudge"]
    assert (n["active_node"], n["stage"]) == ("n3", "nudging")
    assert n["next_nudge_at"]


def say(monkeypatch, prompt):
    """Send a message from the Exec panel; the agent behind it is a stub. Returns what it got."""
    got = []

    async def wrap(text, limited=False):
        return text

    async def stream(text, images, files, limited=False):
        got.append(text)
        yield b""

    class Request:
        async def json(self):
            return {"prompt": prompt}

    async def turn():
        async for _ in (await routes_cc.cc_query(Request())).body_iterator:
            pass
    monkeypatch.setattr(routes_cc.exec_context, "wrap", wrap)
    monkeypatch.setattr(routes_cc.cc_client, "stream_query", stream)
    asyncio.run(turn())
    return got


def awaiting(card_id, at):
    return plan(card_id, stage="awaiting", awaiting_reply=True, last_nudge_at=f"{DAY}T{at}:00")


def test_a_not_yet_in_the_panel_brings_the_same_step_back(board, monkeypatch):
    board.at(f"{DAY}T10:05")
    board.put(awaiting("c1", "10:00"))
    say(monkeypatch, "not yet")
    assert nudge_loop._scan_due_nudges() == []
    board.at(f"{DAY}T12:40")
    assert nudge_loop._scan_due_nudges() == []          # one window: 60 min x 2.6
    board.at(f"{DAY}T12:41")
    assert nudge_loop._scan_due_nudges() == ["c1"]
    assert board.card()["nudge"]["active_node"] == "n1"


def test_an_answer_about_one_card_leaves_the_others_waiting(board, monkeypatch):
    board.at(f"{DAY}T10:40")
    board.put(awaiting("c1", "10:00"), awaiting("c2", "10:30"))
    say(monkeypatch, '[answering: "Packed yet?" card=c1] Not yet')
    waiting = {i: board.card(i)["nudge"]["awaiting_reply"] for i in ("c1", "c2")}
    assert waiting == {"c1": False, "c2": True}
    say(monkeypatch, '[answering: "Packed yet?" card=c1] Not yet')      # a second tap
    assert board.card("c2")["nudge"]["awaiting_reply"]


def test_a_board_that_cannot_be_read_does_not_lose_the_message(board, monkeypatch):
    def broken():
        raise OSError("disk")
    monkeypatch.setattr(helpers, "_load_rd", broken)
    assert say(monkeypatch, "hello") == ["hello"]


def test_a_tap_on_another_days_card_does_not_start_its_loop(board):
    board.put(plan(day=NEXT_DAY))
    n = board.tap("n1")["nudge"]
    assert (n["active_node"], n["stage"], n["next_nudge_at"]) == ("n2", "idle", None)


def test_a_patch_without_a_tap_leaves_the_loop_alone(board):
    state = {"stage": "awaiting", "awaiting_reply": True, "last_nudge_at": f"{DAY}T08:55:00"}
    board.put(plan(**state))

    class Request:
        async def json(self):
            return {"cards": [{"id": "c1", "dir_start_min": 660}]}
    asyncio.run(routes_api.api_rd_patch(Request()))
    n = board.card()["nudge"]
    assert {k: n[k] for k in state} == state
    [card] = json.loads((helpers.DATA_DIR / "rd.json").read_text())["cards"]
    assert card["dir_start_min"] == 660


def test_a_card_moved_after_the_consequences_talk_is_nudged_on_its_new_day(board):
    board.at(f"{DAY}T10:05")
    board.put(plan(stage="consequences", last_nudge_at=f"{DAY}T10:00:00",
                   consequences={"asked_at": None, "answer": "a fee", "decision": None}))
    out = chat_tools._tool_reschedule_after_consequences({"id": "c1", "new_date": NEXT_DAY})
    assert out.get("ok"), out
    board.at(f"{NEXT_DAY}T04:30")
    rd = helpers._load_rd()
    scheduler.layout_day(rd["cards"], today_iso=NEXT_DAY)
    nudge_deadlines.morning_reconcile(rd["cards"], NEXT_DAY)
    helpers._save_rd(rd)
    assert nudge_loop._scan_due_nudges() == []
    board.at(f"{NEXT_DAY}T10:00")
    assert nudge_loop._scan_due_nudges() == ["c1"]


def test_an_unreadable_new_date_leaves_the_loop_running(board):
    board.put(plan(stage="consequences", last_nudge_at=f"{DAY}T10:00:00",
                   consequences={"asked_at": None, "answer": "a fee", "decision": None}))
    before = board.card()
    out = chat_tools._tool_reschedule_after_consequences({"id": "c1", "new_date": "next tuesday"})
    assert "error" in out
    assert board.card() == before


@pytest.mark.parametrize("schedule", [card_schedule.apply_schedule, card_schedule.drop_on_day])
def test_a_card_scheduled_after_midnight_gets_no_slot_a_day_late(board, schedule):
    board.at("2026-12-02T00:30")
    card = {**plan(), "column": "rd", "scheduled_day": None}
    card.pop("dir_start_min")
    board.put(card)
    assert schedule("c1", "2026-12-02") == {"scheduled_day": "2026-12-02"}
    assert "dir_start_min" not in board.card()      # the 4:30 run places it


def test_scheduling_for_today_in_the_daytime_still_places_the_card(board):
    board.put({**plan(), "column": "rd", "scheduled_day": None})
    card_schedule.apply_schedule("c1", DAY)
    assert board.card()["dir_start_min"] == 9 * 60


@pytest.mark.parametrize("field, value", [
    ("estimated_time", "30 min"), ("prep_time", "soon"), ("dir_start_min", "10:00"),
    ("scheduled_day", "tomorrow")])
@pytest.mark.parametrize("slot", [600, None])
def test_one_malformed_card_does_not_silence_the_others(board, field, value, slot):
    bad = {**plan("bad"), "dir_start_min": slot, field: value}
    board.put(bad, plan("good"))
    board.at(f"{DAY}T10:00")
    assert "good" in nudge_loop._scan_due_nudges()


@pytest.mark.parametrize("column", ["archives", "exile"])
def test_saving_one_card_leaves_a_finished_cards_plan_alone(board, column):
    done = {**plan("old"), "column": column, "prep_time": 20}
    done["nudge"]["graph"]["nodes"].append(
        {"id": "event-start", "label": "old", "done": True, "is_event_start": True, "est_min": 40})
    board.put(done, plan())
    before = board.card("old")
    board.tap("n1")
    assert board.card("old") == before


@pytest.mark.parametrize("day, stage", [(DAY, "idle"), (NEXT_DAY, "nudging")])
def test_a_finished_step_does_not_start_a_loop_that_is_not_running(board, day, stage):
    card = plan(day=day, stage=stage)
    card["nudge"]["graph"]["nodes"][0]["done"] = True
    assert nudge.move_to_next_step(card, helpers._now_et()) == "n2"
    assert (card["nudge"]["stage"], card["nudge"]["next_nudge_at"]) == ("idle", None)


def test_a_plain_answer_is_about_the_card_nudged_last_today(board):
    board.at(f"{DAY}T10:40")
    tomorrow = {**awaiting("c3", "10:35"), "scheduled_day": NEXT_DAY}
    board.put(awaiting("c1", "10:30"), awaiting("c2", "10:00"), tomorrow)
    assert nudge.clear_awaiting_focused("not yet") == "c1"
    assert [board.card(i)["nudge"]["awaiting_reply"] for i in ("c1", "c2", "c3")] == \
        [False, True, True]
    assert nudge.clear_awaiting_focused() == "c2"
    assert nudge.clear_awaiting_focused() is None


def test_a_step_is_named_in_words_or_by_its_card():
    assert nudge.active_label(plan()) == "n1"
    assert nudge.active_label({"title": "tea", "nudge": None}) == "tea"
