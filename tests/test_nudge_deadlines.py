"""When each step of a card is due, worked back from the time the whole card must be done.

nudge_deadlines.py is pure: cards in, ISO times out. The nudge loop reads these on every tick, so
a wrong one is a nudge at the wrong hour. Fixed clock, no live app, no model calls.
"""
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import nudge  # noqa: E402
import nudge_deadlines as nd  # noqa: E402

DAY = "2026-12-01"
NOW = datetime.fromisoformat(f"{DAY}T09:00")


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(nudge, "_now_et", lambda: NOW)
    monkeypatch.setattr(nd, "_now_et", lambda: NOW)
    monkeypatch.setattr(nudge, "_factor", lambda card: 1.0)     # no lateness history
    monkeypatch.setattr(nd, "_factor", lambda card: 1.0)


def _card(*steps, edges=(), **over) -> dict:
    """steps: "id" or ("id", minutes); edges: "ab" = a before b."""
    nodes = [{"id": s, "label": s, "done": False} if isinstance(s, str)
             else {"id": s[0], "label": s[0], "done": False, "est_min": s[1]} for s in steps]
    n = {**nudge.default_nudge_state(), "active_node": nodes[0]["id"] if nodes else None,
         "graph": {"nodes": nodes, "edges": [{"from": e[0], "to": e[1]} for e in edges]}}
    return {"id": "c1", "title": "a task", "column": "hq", "estimated_time": 60, "prep_time": 0,
            "due_date": None, "scheduled_day": DAY, "nudge": n, **over}


def _due(card) -> dict:
    return {n["id"]: n["deadline"][11:16] for n in card["nudge"]["graph"]["nodes"]}


@pytest.mark.parametrize("placed, deadline", [
    # The block's end: slot + whole estimate. A slot wins over the clock time.
    ({"dir_start_min": 600, "scheduled_time": "18:00"}, f"{DAY}T11:00"),
    # The event's start plus the work part (60 minutes less 20 of prep).
    ({"scheduled_time": "18:00", "prep_time": 20}, f"{DAY}T18:40"),
    ({"scheduled_day": None, "due_date": "2026-12-05T08:00"}, "2026-12-05T09:00"),
    # No time at all: nine in the evening of its day, or of today.
    ({}, f"{DAY}T21:00"),
    ({"scheduled_day": "2026-12-04"}, "2026-12-04T21:00"),
    ({"scheduled_day": None}, f"{DAY}T21:00"),
])
def test_the_card_is_due_when_its_block_ends(placed, deadline):
    assert nd.card_deadline(_card(**placed)) == datetime.fromisoformat(deadline)


def test_steps_are_worked_back_from_the_end():
    c = _card(("a", 10), ("b", 20), ("c", 30), edges=["ab", "bc"], dir_start_min=600)
    assert nd.compute_deadlines(c) is True
    assert _due(c) == {"a": "10:10", "b": "10:30", "c": "11:00"}
    assert nd.active_anchor(c) == datetime.fromisoformat(f"{DAY}T10:00")    # start, not end
    assert nd.compute_deadlines(c) is False                                 # nothing new to save


def test_a_step_before_two_others_makes_room_for_the_longer():
    c = _card(("a", 5), ("b", 10), ("c", 40), edges=["ab", "ac"], dir_start_min=600)
    nd.compute_deadlines(c)
    assert _due(c) == {"a": "10:20", "b": "11:00", "c": "11:00"}


def test_steps_without_an_estimate_share_the_time():
    c = _card("a", "b", "c", edges=["ab", "bc"], dir_start_min=600)
    nd.compute_deadlines(c)
    assert [n["est_min"] for n in c["nudge"]["graph"]["nodes"]] == [20, 20, 20]
    many = _card(*"abcdefghijklmnopqrst", dir_start_min=600)     # 20 steps in an hour
    nd.compute_deadlines(many)
    assert many["nudge"]["graph"]["nodes"][0]["est_min"] == 5   # never under five minutes


def test_a_card_with_preparation_gives_the_steps_only_that_time():
    c = _card("a", "b", edges=["ab"], scheduled_time="18:00", prep_time=30)
    nd.compute_deadlines(c)
    assert [n["est_min"] for n in c["nudge"]["graph"]["nodes"]] == [15, 15, 30]


@pytest.mark.parametrize("card", [{"nudge": None}, _card(), _card("a")])
def test_no_active_step_or_no_time_yet_means_no_nudge(card):
    assert nd.active_anchor(card) is None


def test_steps_in_a_circle_still_get_a_time():
    c = _card(("a", 10), ("b", 10), edges=["ab", "ba"], dir_start_min=600)
    nd.compute_deadlines(c)
    assert all(c["nudge"]["graph"]["nodes"][i]["deadline"] for i in (0, 1))


# ── the event itself, after its preparation ──────────────────────────────────

def _event(**over):
    return _card(("pack", 10), ("walk", 20), edges=[("pack", "walk")], scheduled_time="18:00",
                 prep_time=30, **over)


def test_preparation_ends_when_the_event_starts():
    c = _event()
    nd.compute_deadlines(c)
    assert _due(c) == {"pack": "17:40", "walk": "18:00", "event-start": "18:30"}
    # Only the last step leads into the event.
    assert c["nudge"]["graph"]["edges"][1:] == [{"from": "walk", "to": "event-start"}]


def test_the_event_follows_edits_to_the_card():
    c = _event()
    nd.compute_deadlines(c)
    c.update(title="concert", estimated_time=120)
    assert nd.ensure_event_block(c) is True
    evt = c["nudge"]["graph"]["nodes"][-1]
    assert (evt["label"], evt["est_min"]) == ("concert", 90)
    assert nd.ensure_event_block(c) is False


@pytest.mark.parametrize("edit", [
    {"prep_time": 0}, {"estimated_time": 30}, {"is_reminder": True}, {"is_book": True},
    {"column": "rd"}])
def test_the_event_goes_when_the_card_has_none(edit):
    c = _event()
    nd.compute_deadlines(c)
    c.update(edit)
    assert nd.ensure_event_block(c) is True
    graph = c["nudge"]["graph"]
    assert [n["id"] for n in graph["nodes"]] == ["pack", "walk"]
    assert graph["edges"] == [{"from": "pack", "to": "walk"}]
    assert nd.ensure_event_block(c) is False


def test_the_event_starts_open_and_every_change_to_it_is_saved():
    """The loop writes the board only when this answers True."""
    c = _card(scheduled_time="18:00", prep_time=30)
    assert nd.ensure_event_block(c) is True             # no steps: the event alone
    [evt] = c["nudge"]["graph"]["nodes"]
    assert (evt["done"], evt["est_min"]) == (False, 30)
    assert nd.ensure_event_block(c) is False
    c["title"] = "concert"
    assert nd.ensure_event_block(c) is True and evt["label"] == "concert"
    c["nudge"]["graph"]["nodes"].insert(0, {"id": "pack", "label": "pack", "done": False})
    assert nd.ensure_event_block(c) is True
    assert c["nudge"]["graph"]["edges"] == [{"from": "pack", "to": "event-start"}]


def test_a_filled_in_estimate_is_saved_even_when_no_time_moves():
    c = _card("a", dir_start_min=600)
    nd.compute_deadlines(c)
    del c["nudge"]["graph"]["nodes"][0]["est_min"]
    assert nd.compute_deadlines(c) is True
    assert c["nudge"]["graph"]["nodes"][0]["est_min"] == 60
    assert nd.compute_deadlines(_card()) is False       # no steps, nothing to save


def test_a_kind_of_card_that_runs_late_is_nudged_earlier(monkeypatch):
    monkeypatch.setattr(nudge, "_factor", lambda card: 1.5)
    monkeypatch.setattr(nd, "_factor", lambda card: 1.5)
    c = _card(("a", 20), dir_start_min=600)
    nd.compute_deadlines(c)
    assert nd.active_anchor(c) == datetime.fromisoformat(f"{DAY}T10:30")    # 30 minutes, not 20
    assert (nudge._lead(c), nudge.window_for(c)) == (90, 234)


# ── cards with no time of their own ──────────────────────────────────────────

def test_cards_without_a_time_are_spread_over_the_day():
    cards = [_card(id="b", order=2, estimated_time=30), _card(id="a", order=1),
             _card(id="timed", order=0, scheduled_time="18:00"),
             _card(id="placed", order=0, dir_start_min=600),
             _card(id="other day", order=0, scheduled_day="2026-12-02"),
             _card(id="broken", order=1.5, estimated_time="soon"),
             _card(id="finished", order=0)]
    cards[-1]["nudge"]["stage"] = "resolved"
    assert nd.assign_auto_deadlines(cards, DAY, NOW) is True
    due = {c["id"]: c["nudge"]["auto_deadline"] for c in cards if c["nudge"]["auto_deadline"]}
    assert due == {"a": f"{DAY}T10:00:00", "b": f"{DAY}T10:30:00"}
    assert nd.card_deadline(cards[1]) == datetime.fromisoformat(f"{DAY}T10:00")
    # Given once: a later tick moves nothing, and a new card queues behind.
    later = datetime.fromisoformat(f"{DAY}T09:30")
    assert nd.assign_auto_deadlines(cards[:2], DAY, later) is False
    new = _card(id="new", order=3)
    nd.assign_auto_deadlines([*cards[:2], new], DAY, later)
    assert new["nudge"]["auto_deadline"] == f"{DAY}T11:30:00"


# ── half past four in the morning ────────────────────────────────────────────

def _yesterday(**over):
    c = _card(("a", 60), **over)
    c["nudge"].update(stage="awaiting", awaiting_reply=True, last_nudge_text="well?",
                      next_nudge_at="2026-11-30T22:00:00", window_deadline="2026-11-30T23:00:00",
                      auto_deadline="2026-11-30T21:00:00", redecompose_count=2)
    return c


def test_a_card_planned_for_today_starts_fresh():
    c = _yesterday(dir_start_min=600)
    nd.morning_reconcile([c], DAY)
    n = c["nudge"]
    assert (n["stage"], n["next_nudge_at"], n["first_nudge_at"]) == \
        ("nudging", f"{DAY}T10:00:00", f"{DAY}T10:00:00")
    assert (n["awaiting_reply"], n["window_deadline"], n["auto_deadline"], n["last_nudge_text"]) \
        == (False, None, None, "")
    assert (n["redecompose_count"], n["active_node"]) == (2, "a")   # history stays


def test_a_card_not_planned_for_today_waits_for_its_day():
    c = _yesterday(scheduled_day="2026-12-04")
    nd.morning_reconcile([c], DAY)
    n = c["nudge"]
    assert (n["stage"], n["next_nudge_at"], n["awaiting_reply"]) == ("idle", None, False)


def test_a_finished_loop_stays_finished():
    c = _yesterday(dir_start_min=600)
    c["nudge"]["stage"] = "resolved"
    before = dict(c["nudge"])
    nd.morning_reconcile([c, _card(nudge=None), _card()], DAY)
    assert c["nudge"] == before


# ── a plan is one step after another ─────────────────────────────────────────

@pytest.mark.parametrize("edges, order", [
    ([], "abc"), (["ca"], "bca"), (["cb", "ba"], "cba"), (["ab", "ba"], "cab"),
    (["aa", "ax"], "abc")])
def test_a_plan_with_branches_becomes_one_line(edges, order):
    graph = nudge._normalize_graph({
        "nodes": [{"id": i} for i in "abc"] + [{"label": "no id"}],
        "edges": [{"from": e[0], "to": e[1]} for e in edges], "active_node": "gone"})
    assert "".join(n["id"] for n in graph["nodes"]) == order
    assert ["".join(e.values()) for e in graph["edges"]] == [order[:2], order[1:]]
    assert graph["active_node"] == order[0]


def test_a_step_keeps_what_it_came_with():
    made = "2026-11-01T08:00:00"
    graph = nudge._normalize_graph({"nodes": [
        {"label": "no id"}, {"id": "a", "label": "A", "done": True, "est_min": "20",
                             "tl_offset": 15, "created_at": made},
        {"id": "b", "est_min": "soon"},
        {"id": "e", "is_event_start": True}], "edges": [{"from": "a", "to": "b"}]})
    a, b, e = graph["nodes"]
    assert a == {"id": "a", "label": "A", "done": True, "depth": 0, "est_min": 20,
                 "tl_offset": 15, "created_at": made}
    assert (b["done"], b["created_at"], "est_min" in b) == (False, NOW.isoformat(), False)
    assert e["is_event_start"] is True and graph["active_node"] == "b"
    assert graph["edges"] == [{"from": "a", "to": "b"}]     # the event is tied on later


def test_the_first_open_step_is_one_that_can_be_started():
    nodes = [{"id": i, "done": False} for i in "bac"]
    edges = [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]
    assert nudge._first_open(nodes, edges) == "a"
    nodes[1]["done"] = True
    assert nudge._first_open(nodes, edges) == "b"
    assert nudge._first_open([{"id": "b"}], edges) == "b"       # the step before it was deleted
    assert nudge._first_open([{"id": "b", "done": True}], []) is None
