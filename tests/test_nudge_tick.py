"""One tick of the nudge loop: plan the cards that have no plan, re-check the ones that were
edited, nudge the step whose time has come.

Each of the three calls a model for several seconds, and the board can change meanwhile. What
Wai did in those seconds must survive: that is most of what is pinned here. The model and the
open page are faked, the clock is fixed, no live app.
"""
import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import helpers  # noqa: E402
import nudge  # noqa: E402
import nudge_deadlines  # noqa: E402
import nudge_loop  # noqa: E402
import scheduler  # noqa: E402

DAY = "2026-12-01"


def _graph(*ids, done=()):
    return {"nodes": [{"id": i, "label": i, "done": i in done, "depth": 0, "est_min": 20}
                      for i in ids],
            "edges": [{"from": a, "to": b} for a, b in zip(ids, ids[1:])]}


def _card(card_id="c1", steps=("n1", "n2", "n3"), **over):
    """An hour's card placed at 10:00, on the board for DAY."""
    n = {**nudge.default_nudge_state(), "graph": _graph(*steps),
         "active_node": steps[0] if steps else None}
    return {"id": card_id, "title": card_id, "column": "hq", "estimated_time": 60, "prep_time": 0,
            "scheduled_day": DAY, "dir_start_min": 600, "order": 0, "nudge": n, **over}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(nudge_loop, "_nudge_retry_after", {})
    monkeypatch.setattr(nudge_loop, "_nudges_inflight", set())
    helpers._json_cache.clear()
    w = SimpleNamespace(asked=[], pushed=[], stored=[], during=None,
                        plan={**_graph("a", "b"), "active_node": "a", "nudge_text": "start a"},
                        triage={"needs_update": False})

    def at(clock):
        now = datetime.fromisoformat(f"{DAY}T{clock}")
        for mod in (helpers, nudge, nudge_deadlines, scheduler):
            monkeypatch.setattr(mod, "_now_et", lambda: now)

    def answers(kind, get):
        def call(card):
            w.asked.append((kind, card["id"]))
            if w.during:
                w.during()
            out = get()
            if isinstance(out, Exception):
                raise out
            return out
        return call

    async def push(payload):
        w.pushed.append(payload)
    monkeypatch.setattr(nudge_loop._nllm, "decompose_sync", answers("plan", lambda: w.plan))
    monkeypatch.setattr(nudge_loop._nllm, "nudge_text_sync", answers("text", lambda: "do it"))
    monkeypatch.setattr(nudge_loop._nllm, "triage_sync", answers("triage", lambda: w.triage))
    monkeypatch.setattr(nudge_loop, "push_to_monitor", push)
    monkeypatch.setattr(nudge_loop, "append_monitor_comment",
                        lambda text, card_id: w.stored.append((card_id, text)))
    w.at = at
    w.put = lambda *cards: helpers._save_rd({"columns": [], "cards": list(cards)})
    w.card = lambda card_id="c1": helpers._find_card(helpers._load_rd(), card_id)
    w.tick = lambda: asyncio.run(nudge_loop._nudge_tick())

    def edit(change, card_id="c1"):
        rd = helpers._load_rd()
        change(helpers._find_card(rd, card_id))
        helpers._save_rd(rd)
    w.edit = edit
    at("10:00")
    yield w
    helpers._json_cache.clear()


# ── nudging ──────────────────────────────────────────────────────────────────

def test_a_step_is_nudged_once_when_it_should_start(world):
    world.put(_card())
    world.at("09:59")
    assert world.tick()["fired"] == [] and world.asked == []
    world.at("10:00")
    assert world.tick()["fired"] == ["c1"]
    n = world.card()["nudge"]
    assert (n["stage"], n["awaiting_reply"], n["last_nudge_text"], n["last_nudge_at"]) == \
        ("awaiting", True, "do it", f"{DAY}T10:00:00")
    assert world.stored == [("c1", "do it")]
    assert world.pushed == [{"thinking": True}, {"thinking": False},
                            {"comment": "do it", "card_id": "c1"}, {"cards_changed": True}]
    world.at("15:00")
    assert world.tick()["fired"] == []      # silence until she answers


@pytest.mark.parametrize("state", [
    {"scheduled_day": "2026-12-02"}, {"column": "rd"}, {"is_reminder": True}])
def test_a_card_not_for_today_is_not_nudged(world, state):
    c = _card(**state)
    c["nudge"].update(stage="nudging", next_nudge_at=f"{DAY}T08:00:00")
    world.put(c)
    assert world.tick()["fired"] == [] and world.asked == []


def test_a_finished_card_is_not_nudged(world):
    c = _card()
    c["nudge"].update(stage="resolved", next_nudge_at=f"{DAY}T08:00:00")
    world.put(c)
    assert world.tick()["fired"] == [] and world.asked == []


def test_a_card_being_worked_on_is_not_picked_up_twice(world):
    """/api/nudge/tick can run beside the loop."""
    pending = _edited(id="edited")
    world.put(_card("due"), _card("bare", steps=(), dir_start_min=900), pending)
    seen = []
    world.during = lambda: seen.append((world.asked[-1], [
        *nudge_loop._scan_triage(), *nudge_loop._scan_missing_graphs(),
        *nudge_loop._scan_due_nudges()]))
    world.tick()
    assert seen == [(("triage", "edited"), ["bare", "due"]), (("plan", "bare"), ["due"]),
                    (("text", "due"), [])]
    assert nudge_loop._nudges_inflight == set()


def test_moving_the_card_moves_the_nudge(world):
    world.put(_card())
    world.at("09:00")
    world.tick()
    world.edit(lambda c: c.update(dir_start_min=720))
    world.at("10:30")
    assert world.tick()["fired"] == []
    assert world.card()["nudge"]["next_nudge_at"] == f"{DAY}T12:00:00"


@pytest.mark.parametrize("change", [
    lambda c: c.update(column="archives"),
    lambda c: c.update(scheduled_day="2026-12-03"),
    lambda c: c["nudge"].update(awaiting_reply=True),
])
def test_a_nudge_overtaken_while_it_was_written_is_dropped(world, change):
    world.put(_card())
    world.during = lambda: world.edit(change)
    assert world.tick()["fired"] == []
    assert world.stored == [] and world.pushed == [{"thinking": True}, {"thinking": False}]
    assert world.card()["nudge"]["last_nudge_at"] is None


def test_an_edit_made_while_the_nudge_was_written_is_kept(world):
    world.put(_card(), _card("other", dir_start_min=900))
    world.during = lambda: world.edit(lambda c: c.update(notes="bring keys"))
    world.tick()
    assert world.card()["notes"] == "bring keys" and world.card()["nudge"]["awaiting_reply"]


def test_a_nudge_that_cannot_be_stored_still_reaches_the_page(world, monkeypatch):
    def full(text, card_id):
        raise OSError("disk full")
    monkeypatch.setattr(nudge_loop, "append_monitor_comment", full)
    world.put(_card())
    assert world.tick()["fired"] == ["c1"]
    assert {"comment": "do it", "card_id": "c1"} in world.pushed


def test_a_failing_model_is_left_alone_for_five_minutes(world, monkeypatch):
    clock = SimpleNamespace(t=1000.0)
    monkeypatch.setattr(nudge_loop.time, "monotonic", lambda: clock.t)
    world.put(_card(), _card("later", dir_start_min=601))
    world.at("10:01")

    def text(card):
        world.asked.append(("text", card["id"]))
        if card["id"] == "c1" and clock.t < 1300:
            raise RuntimeError("529")
        return "do it"
    monkeypatch.setattr(nudge_loop._nllm, "nudge_text_sync", text)
    assert world.tick()["fired"] == ["later"]       # the other card is not held up
    assert world.pushed[1] == {"thinking": False}   # and the dots stop
    world.asked.clear()
    clock.t = 1299
    assert world.tick()["fired"] == [] and world.asked == []    # not even asked
    clock.t = 1300
    assert world.tick()["fired"] == ["c1"]
    assert nudge_loop._nudge_retry_after == {} and nudge_loop._nudges_inflight == set()


# ── planning ─────────────────────────────────────────────────────────────────

def test_a_card_without_a_plan_gets_one_without_a_nudge(world):
    world.put(_card(steps=(), dir_start_min=900))
    assert world.tick() == {"ok": True, "fired": [], "built": ["c1"], "triaged": []}
    n = world.card()["nudge"]
    assert [(s["id"], s["deadline"][11:16]) for s in n["graph"]["nodes"]] == \
        [("a", "15:40"), ("b", "16:00")]
    assert n["active_node"] == "a" and world.stored == []
    assert world.pushed == [{"cards_changed": True}]
    world.tick()
    assert world.asked == [("plan", "c1")]


@pytest.mark.parametrize("kind", [{"column": "rd"}, {"is_reminder": True}, {"is_book": True}])
def test_only_work_in_hand_is_planned(world, kind):
    world.put(_card(steps=(), **kind))
    world.tick()
    assert world.asked == []


def test_a_failed_plan_waits_before_it_is_tried_again(world, monkeypatch):
    clock = SimpleNamespace(t=1000.0)
    monkeypatch.setattr(nudge_loop.time, "monotonic", lambda: clock.t)
    good, world.plan = world.plan, RuntimeError("529")
    world.put(_card(steps=(), dir_start_min=900))
    for clock.t in (1000, 1299):
        assert world.tick()["built"] == []
    assert len(world.asked) == 1
    clock.t, world.plan = 1300, good
    assert world.tick()["built"] == ["c1"]


@pytest.mark.parametrize("change", [
    lambda c: c.update(column="exile"),
    lambda c: c["nudge"].update(graph=_graph("mine")),
])
def test_a_plan_overtaken_while_it_was_made_is_dropped(world, change):
    world.put(_card(steps=(), dir_start_min=900))
    world.during = lambda: world.edit(change)
    assert world.tick()["built"] == []
    assert "a" not in [s["id"] for s in world.card()["nudge"]["graph"]["nodes"]]


def test_a_plan_naming_a_step_it_lacks_starts_at_the_first(world):
    world.plan["active_node"] = "gone"
    world.put(_card(steps=(), dir_start_min=900))
    world.tick()
    assert world.card()["nudge"]["active_node"] == "a"


# ── re-checking an edited card ───────────────────────────────────────────────

def _edited(**over):
    c = _card(dir_start_min=900, **over)
    c["nudge"]["triage_pending"] = True
    return c


def test_an_edit_that_changes_the_work_replaces_the_plan(world):
    world.triage = {"needs_update": True, **_graph("x", "y"), "active_node": "x"}
    world.put(_edited())
    assert world.tick()["triaged"] == ["c1"]
    n = world.card()["nudge"]
    assert ([s["id"] for s in n["graph"]["nodes"]], n["active_node"], n["triage_pending"]) == \
        (["x", "y"], "x", False)
    assert n["graph"]["nodes"][1]["deadline"] == f"{DAY}T16:00:00"
    assert world.pushed == [{"cards_changed": True}]


@pytest.mark.parametrize("answer", [
    {"needs_update": False, **_graph("x"), "active_node": "x"},
    {"needs_update": True, "nodes": []}, {}])
def test_an_edit_that_does_not_keeps_the_plan_and_is_not_asked_again(world, answer):
    world.triage = answer
    world.put(_edited())
    assert world.tick()["triaged"] == []
    n = world.card()["nudge"]
    assert (n["active_node"], n["triage_pending"]) == ("n1", False) and world.pushed == []
    world.tick()
    assert world.asked == [("triage", "c1")]


def test_a_step_finished_during_the_check_is_not_undone(world):
    world.triage = {"needs_update": True, **_graph("x"), "active_node": "x"}
    world.put(_edited())
    world.during = lambda: world.edit(
        lambda c: c["nudge"]["graph"]["nodes"][0].update(done=True))
    assert world.tick()["triaged"] == []
    n = world.card()["nudge"]
    assert n["graph"]["nodes"][0]["done"] is True
    assert n["triage_pending"] is True      # asked again on the next tick, about the new plan


def test_a_card_deleted_during_the_check_stays_deleted(world):
    world.put(_edited())
    world.during = lambda: world.put()
    assert world.tick()["triaged"] == []
    assert helpers._load_rd()["cards"] == []


def test_a_failed_check_waits_and_does_not_stop_the_tick(world):
    world.triage = RuntimeError("529")
    world.put(_edited(), _card("due"))
    assert world.tick()["fired"] == ["due"]
    world.tick()
    assert world.asked.count(("triage", "c1")) == 1


# ── one card never holds up another ──────────────────────────────────────────

def test_cards_that_need_nothing_do_not_stop_the_scans(world, monkeypatch):
    monkeypatch.setattr(nudge_loop, "_nudge_retry_after", {"plan": 1e18, "check": 1e18})
    world.put(_card("reminder", steps=(), is_reminder=True), _card("plan", steps=()),
              _edited(card_id="check"), _card("planned", dir_start_min=900),
              _card("bare", steps=()), _edited(card_id="edited"))
    assert nudge_loop._scan_missing_graphs() == ["bare"]
    assert nudge_loop._scan_triage() == ["edited"]


@pytest.mark.parametrize("over", [{"column": "archives"}, {"is_reminder": True}])
def test_a_card_that_is_no_longer_work_keeps_its_plan_untouched(world, over):
    c = _edited(**over)
    world.put(c)
    world.tick()
    assert world.asked == [] and world.card() == c


def test_a_card_for_another_day_shows_when_its_steps_are_due(world):
    world.put(_card(scheduled_day="2026-12-02"))
    world.tick()
    assert world.card()["nudge"]["graph"]["nodes"][0]["deadline"] == "2026-12-02T10:20:00"
    assert world.card()["nudge"]["stage"] == "idle"


@pytest.mark.parametrize("step", [
    nudge_loop._fire_nudge, nudge_loop._build_graph, nudge_loop._run_triage])
def test_a_card_deleted_before_its_turn_costs_nothing(world, step):
    world.put()
    assert asyncio.run(step("gone")) is False and world.asked == []


def test_a_plan_without_a_message_gets_one_asked_for(world):
    world.put(_card(steps=()))
    world.plan = {**world.plan, "nudge_text": "  "}
    assert asyncio.run(nudge_loop._fire_nudge("c1")) is True
    assert world.stored == [("c1", "do it")]
    assert [nd["id"] for nd in world.card()["nudge"]["graph"]["nodes"]][:2] == ["a", "b"]
