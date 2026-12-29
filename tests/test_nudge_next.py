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
    """The board half of the 4:30 run, as build_morning does it."""
    rd = helpers._load_rd()
    cards = rd["cards"]
    morning._archive_passed_no_rollover(cards, day)
    restack = morning._roll_and_schedule(cards, day)
    restack |= {c["id"] for c in cards
                if scheduler.is_dir_card(c, day) and c.get("dir_start_min") is None}
    scheduler.layout_day(cards, today_iso=day, only_ids=restack)
    nudge_deadlines.morning_reconcile(cards, day)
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
    world.put(card)
    assert nudge_next.next_nudge() is None


def test_a_due_card_goes_out_now_or_when_its_wait_ends(world, clock, monkeypatch):  # noqa: F811
    world.put(_card(dir_start_min=480))
    assert nudge_next.next_nudge() == f"{DAY}T09:00:00"
    monkeypatch.setattr(nudge_next.time, "monotonic", lambda: 1000.0)
    nudge_loop._nudge_retry_after["c1"] = 1300.0
    assert nudge_next.next_nudge() == f"{DAY}T09:05:00"


def test_a_time_after_the_morning_run_is_not_promised(world, clock):  # noqa: F811
    clock(f"{NEXT}T02:00:00")       # still DAY until 4:30
    world.put(_nudged(stage="nudging", last_nudge_at=f"{NEXT}T01:00:00",
                      next_nudge_at=f"{NEXT}T04:29:00"))
    assert nudge_next.next_nudge() == f"{NEXT}T04:29:00"
    world.edit(lambda c: c["nudge"].update(next_nudge_at=f"{NEXT}T04:30:00"))
    assert nudge_next.next_nudge() is None      # the card rolls over: its new time is open


# ── a later day ──────────────────────────────────────────────────────────────

def _on(day, card_id="fixed", at="12:30", **over):
    c = _card(card_id, scheduled_day=day, scheduled_time=at, **over)
    del c["dir_start_min"]
    return c


@pytest.mark.parametrize("at, prep, said", [
    ("12:30", 0, "12:30:00"), ("12:30", 30, "12:00:00"), ("04:40", 30, "04:30:00")])
def test_a_fixed_card_on_a_later_day_is_promised_and_kept(
        world, clock, at, prep, said):  # noqa: F811
    c = _on(NEXT, at=at, prep_time=prep)
    if prep:
        for nd in c["nudge"]["graph"]["nodes"]:
            nd["est_min"] = 10
    world.put(c)
    assert nudge_next.next_nudge() == f"{NEXT}T{said}"
    clock(f"{NEXT}T04:30:00")
    _morning_run(NEXT)
    if said == "04:30:00":
        assert world.tick()["fired"] == ["fixed"]
    else:
        _loop_keeps(world, clock, f"{NEXT}T{said}")


def _slotless(day, **over):
    c = _card("open", scheduled_day=day, **over)
    c.pop("dir_start_min")
    return c


def test_steps_longer_than_the_card_never_start_before_the_day_does(world, clock):  # noqa: F811
    c = _on(NEXT, at="05:00")
    c["nudge"]["graph"]["nodes"][1]["est_min"] = 90
    world.put(c)
    assert nudge_next.next_nudge() == f"{NEXT}T04:30:00"


def test_an_unfinished_card_of_today_is_not_promised_for_tomorrow(world, clock):  # noqa: F811
    world.put(_on(DAY, nudge={**_card()["nudge"], "stage": "awaiting", "awaiting_reply": True}))
    assert nudge_next.next_nudge() is None      # she may finish it tonight


@pytest.mark.parametrize("other", [
    _slotless(NEXT),                                                    # stacks from 10:00
    _nudged("open", stage="awaiting", awaiting_reply=True),             # rolls over to NEXT
    {**_nudged("open", stage="awaiting", awaiting_reply=True), "dir_start_min": 1200},
    _slotless(None, column="rd", due_date=NEXT),                        # joins the board at 4:30
    _on(NEXT, "open", "15:00", nudge=None),                             # has no plan yet
])
def test_no_promise_when_another_card_could_come_first(world, clock, other):  # noqa: F811
    world.put(_on(NEXT), other)
    assert nudge_next.next_nudge() is None


@pytest.mark.parametrize("other", [
    _slotless(AFTER), _on(NEXT, "open", "15:00"),
    _nudged("open", stage="resolved"),
    {**_nudged("open", stage="awaiting", awaiting_reply=True), "no_rollover": True},
    _slotless(None),
])
def test_a_card_that_cannot_come_first_does_not_hide_the_time(world, clock, other):  # noqa: F811
    world.put(_on(NEXT), other)
    assert nudge_next.next_nudge() == f"{NEXT}T12:30:00"


def test_a_fixed_card_before_the_stack_is_promised_beside_open_ones(world, clock):  # noqa: F811
    world.put(_on(NEXT, at="09:00"), _slotless(NEXT))
    assert nudge_next.next_nudge() == f"{NEXT}T09:00:00"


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
