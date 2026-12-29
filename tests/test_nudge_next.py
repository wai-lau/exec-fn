"""`next_nudge` in GET /api/hq: the time a wall screen shows must be a time the loop keeps.

So the forecast is checked against the loop itself: silent one minute before, a nudge on the
minute, across the 4:30 run too. The model and the clock are faked, no live app.
"""
import json
from datetime import datetime, timedelta

import pytest

from test_nudge_tick import DAY, _card, world  # noqa: F401  (world is a fixture)

import helpers
import morning
import nudge_deadlines
import nudge_loop
import nudge_next
import scheduler

NEXT, AFTER = "2026-12-02", "2026-12-03"


@pytest.fixture
def clock(world, monkeypatch):  # noqa: F811
    def at(iso):
        now = datetime.fromisoformat(iso)
        import nudge
        for mod in (helpers, nudge, nudge_deadlines, scheduler):
            monkeypatch.setattr(mod, "_now_et", lambda: now)
    at(f"{DAY}T09:00:00")
    return at


def _nudged(card_id="c1", **state):
    c = _card(card_id)
    c["nudge"].update(state)
    return c


def _morning_run(day):
    """The board half of the 4:30 run."""
    rd = helpers._load_rd()
    morning.settle_day(rd["cards"], day)
    helpers._save_rd(rd)


def _loop_keeps(world, clock, iso):  # noqa: F811
    """The real loop sends nothing a minute before `iso` and one nudge at it."""
    clock((datetime.fromisoformat(iso) - timedelta(minutes=1)).isoformat())
    assert world.tick()["fired"] == []
    clock(iso)
    assert len(world.tick()["fired"]) == 1


# ── today ────────────────────────────────────────────────────────────────────

def test_the_earliest_card_today_gives_the_time(world, clock):  # noqa: F811
    world.put(_card("late", dir_start_min=900), _card("early", dir_start_min=660))
    assert nudge_next.next_nudge() == f"{DAY}T11:00:00"
    _loop_keeps(world, clock, f"{DAY}T11:00:00")


def test_a_card_with_no_slot_counts_at_the_time_the_loop_gives_it(world, clock):  # noqa: F811
    c = _card()
    del c["dir_start_min"]
    c["nudge"]["graph"]["nodes"] = c["nudge"]["graph"]["nodes"][2:]     # 20 of its 60 minutes
    c["nudge"].update(active_node="n3")
    c["nudge"]["graph"]["edges"] = []
    world.put(c)
    said = nudge_next.next_nudge()
    assert said == f"{DAY}T09:40:00"
    assert world.tick()["fired"] == []      # the loop's own first look pins the same time
    assert nudge_next.next_nudge() == said
    _loop_keeps(world, clock, said)


def test_a_step_asked_about_again_keeps_its_own_time(world, clock):  # noqa: F811
    world.put(_nudged(stage="nudging", last_nudge_at=f"{DAY}T08:00:00",
                      next_nudge_at=f"{DAY}T10:45:00"))
    assert nudge_next.next_nudge() == f"{DAY}T10:45:00"
    _loop_keeps(world, clock, f"{DAY}T10:45:00")


@pytest.mark.parametrize("card", [
    _nudged(stage="awaiting", awaiting_reply=True, last_nudge_at=f"{DAY}T08:00:00"),
    _nudged(stage="awaiting", awaiting_reply=True, last_nudge_at=f"{DAY}T08:00:00",
            next_nudge_at=f"{DAY}T10:00:00"),
    _nudged(stage="resolved", next_nudge_at=f"{DAY}T10:00:00"),
    _nudged(stage="consequences"),
    _card(steps=()),
    _card(column="rd"), _card(is_reminder=True), _card(is_book=True),
])
def test_a_card_that_stays_silent_gives_no_time(world, clock, card):  # noqa: F811
    world.put({**card, "no_rollover": True})        # else it comes back tomorrow
    assert nudge_next.next_nudge() is None


def test_a_due_card_goes_out_now_or_when_its_wait_ends(world, clock, monkeypatch):  # noqa: F811
    world.put(_card(dir_start_min=480))
    assert nudge_next.next_nudge() == f"{DAY}T09:00:00"
    monkeypatch.setattr(nudge_next.time, "monotonic", lambda: 1000.0)
    nudge_loop._nudge_retry_after["c1"] = 1300.0
    assert nudge_next.next_nudge() == f"{DAY}T09:05:00"


def test_a_time_after_the_morning_run_gives_way_to_the_new_day(world, clock):  # noqa: F811
    clock(f"{NEXT}T02:00:00")       # still DAY until 4:30
    world.put(_nudged(stage="nudging", last_nudge_at=f"{NEXT}T01:00:00",
                      next_nudge_at=f"{NEXT}T04:29:00"))
    assert nudge_next.next_nudge() == f"{NEXT}T04:29:00"
    world.edit(lambda c: c["nudge"].update(next_nudge_at=f"{NEXT}T04:30:00"))
    assert nudge_next.next_nudge() == f"{NEXT}T10:00:00"    # rolled over, first in the stack


# ── a later day ──────────────────────────────────────────────────────────────

def _on(day, card_id="fixed", at="12:30", **over):
    c = _card(card_id, scheduled_day=day, scheduled_time=at, **over)
    del c["dir_start_min"]
    return c


def _slotless(day, **over):
    c = _card("open", scheduled_day=day, **over)
    c.pop("dir_start_min")
    return c


def _asked(**over):
    """A card of today that was asked about and not answered."""
    return {**_nudged("open", stage="awaiting", awaiting_reply=True,
                      last_nudge_at=f"{DAY}T08:00:00"), **over}


def _long_steps(card):
    card["nudge"]["graph"]["nodes"][1]["est_min"] = 90
    return card


@pytest.mark.parametrize("cards, said", [
    ([_on(NEXT)], f"{NEXT}T12:30:00"),
    ([_on(AFTER)], f"{AFTER}T12:30:00"),
    ([_on("2026-12-07")], "2026-12-07T12:30:00"),
    ([_on(NEXT, at="01:00")], f"{AFTER}T01:00:00"),                     # past midnight
    ([_long_steps(_on(NEXT, at="05:00"))], f"{NEXT}T04:30:00"),         # never before 4:30
    ([_on(NEXT), _slotless(NEXT)], f"{NEXT}T10:00:00"),                 # stacks from 10:00
    ([_on(NEXT, at="09:00"), _slotless(NEXT)], f"{NEXT}T09:00:00"),
    ([_on(NEXT, at="09:30"), _slotless(AFTER)], f"{NEXT}T09:30:00"),
    ([_on(NEXT), _asked(dir_start_min=1200)], f"{NEXT}T10:00:00"),      # rolls over
    ([_on(NEXT), _asked(no_rollover=True)], f"{NEXT}T12:30:00"),        # does not
    ([_on(NEXT), _nudged("open", stage="resolved")], f"{NEXT}T12:30:00"),
    ([_on(NEXT), _slotless(None)], f"{NEXT}T12:30:00"),
])
def test_a_later_day_is_what_the_morning_run_and_the_loop_will_do(
        world, clock, cards, said):  # noqa: F811
    world.put(*cards)
    assert nudge_next.next_nudge() == said
    day = NEXT
    while f"{day}T04:30:00" <= said:    # the real thing, a run a day, a look every five minutes
        now = datetime.fromisoformat(f"{day}T04:30:00")
        clock(now.isoformat())
        _morning_run(day)
        day = (now + timedelta(days=1)).date().isoformat()
        while now.isoformat() < min(said, f"{day}T04:30:00"):
            clock(now.isoformat())
            assert world.tick()["fired"] == []
            now += timedelta(minutes=5)
    clock(said)
    assert len(world.tick()["fired"]) == 1


def test_a_card_with_no_plan_yet_is_not_counted(world, clock):  # noqa: F811
    world.put(_on(NEXT), _on(NEXT, "open", "09:00", nudge=None))
    assert nudge_next.next_nudge() == f"{NEXT}T12:30:00"


# ── the route ────────────────────────────────────────────────────────────────

def test_the_board_file_and_the_rest_of_the_answer_stay_as_they_were(world, clock):  # noqa: F811
    import hq
    import routes_api
    world.put(_card(), _on(NEXT))
    saved = (helpers.DATA_DIR / "rd.json").read_bytes()
    got = routes_api.api_hq_get("2026-12-01")
    assert got.pop("next_nudge") == f"{DAY}T10:00:00"
    assert got == hq.get_week_data("2026-12-01")
    assert (helpers.DATA_DIR / "rd.json").read_bytes() == saved
    assert routes_api.api_hq_get("2027-03-01")["next_nudge"] == f"{DAY}T10:00:00"


def test_a_broken_card_neither_hides_the_time_nor_breaks_the_board(
        world, clock, monkeypatch):  # noqa: F811
    world.put(_card("broken", estimated_time="long", dir_start_min=540), _card())
    assert nudge_next.next_nudge() == f"{DAY}T10:00:00"
    (helpers.DATA_DIR / "rd.json").write_text(json.dumps({"cards": []}))
    assert nudge_next.next_nudge() is None
    monkeypatch.setattr(nudge_next, "_next", lambda *a: 1 / 0)
    assert nudge_next.next_nudge() is None
