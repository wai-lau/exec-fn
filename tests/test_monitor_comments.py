"""Exec's unasked remarks: which activity earns one, when it is written, what happens on failure.

A remark comes 60 seconds after the last change, or at once when the panel asks. The model and
the open page are faked and the wait is skipped, no live app.
"""
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import helpers  # noqa: E402
import monitor  # noqa: E402

NOW = datetime.now(timezone.utc)
START = (NOW - timedelta(minutes=10)).timestamp()     # the last remark was ten minutes ago


def _entry(action="moved", minutes_ago=1.0, **over):
    e = {"ts": (NOW - timedelta(minutes=minutes_ago)).isoformat(), "action": action,
         "title": "a task", "source": "rd", "id": "c1"}
    if action == "moved":
        e.update(from_col="hq", to_col="archives")
    return {**e, **over}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_ACTIVITY_LOG", tmp_path / "activity_log.json")
    monkeypatch.setattr(monitor, "_monitor_last_comment_ts", START)
    monkeypatch.setattr(monitor, "_monitor_task", None)
    helpers._json_cache.clear()
    w = SimpleNamespace(pushed=[], stored=[], asked=[], answer="noted.")

    async def write(start):
        w.asked.append(start)
        if callable(w.answer):
            return await w.answer()
        if isinstance(w.answer, Exception):
            raise w.answer
        return w.answer

    async def push(payload):
        w.pushed.append(payload)
    w.write = monitor.generate_encouragement
    monkeypatch.setattr(monitor, "generate_encouragement", write)
    monkeypatch.setattr(monitor, "push_to_monitor", push)
    monkeypatch.setattr(monitor, "append_monitor_comment", w.stored.append)
    w.log = lambda *entries: (tmp_path / "activity_log.json").write_text(json.dumps(entries))
    w.cards = lambda *cards: helpers._save_rd({"columns": [], "cards": list(cards)})
    w.run = lambda: asyncio.run(monitor._run_monitor(delay=0))
    yield w
    helpers._json_cache.clear()


@pytest.mark.parametrize("entry, earns", [
    (_entry(), True), (_entry(to_col="exile"), True), (_entry(to_col="hq"), False),
    (_entry(is_reminder=True), False), (_entry("advanced"), True), (_entry("created"), False),
    (_entry("updated"), False), (_entry("updated", is_book=True), True),
    (_entry(actor="morning"), False), (_entry(minutes_ago=11), False), (_entry(ts="then"), False)])
def test_what_earns_a_remark(world, entry, earns):
    world.log(entry)
    world.run()
    assert world.stored == (["noted."] if earns else [])
    want = [{"thinking": True}, {"thinking": False}, {"comment": "noted."}] if earns else []
    assert world.pushed == want


def test_the_same_activity_is_remarked_on_once(world):
    world.log(_entry())
    world.run()
    world.run()
    assert world.asked == [START]


@pytest.mark.parametrize("answer, tries", [(RuntimeError("529"), 2), ("", 1)])
def test_a_failed_remark_is_tried_again_and_an_empty_one_is_not(world, answer, tries):
    world.log(_entry())
    world.answer = answer
    world.run()
    assert world.stored == [] and world.pushed == [{"thinking": True}, {"thinking": False}]
    world.run()
    assert len(world.asked) == tries


def test_a_new_change_restarts_the_wait_and_clears_the_dots(world):
    """The second change arrives while the first remark is being written: one remark, for both."""
    world.log(_entry())

    async def go():
        started = asyncio.Event()

        async def slow():
            started.set()
            await asyncio.sleep(60)
        world.answer = slow
        first = asyncio.create_task(monitor._run_monitor(delay=0))
        monitor._monitor_task = first
        await started.wait()
        monitor.schedule_monitor()
        with pytest.raises(asyncio.CancelledError):
            await first
        waiting = monitor._monitor_task
        assert not waiting.done()           # the new one is in its 60 seconds
        world.answer = "both."
        assert await monitor.flush_monitor() == {"ok": True, "fired": True}
        await monitor._monitor_task
        assert waiting.done()
    asyncio.run(go())
    assert world.stored == ["both."] and world.asked == [START, START]
    assert world.pushed[1] == {"thinking": False}


@pytest.mark.parametrize("entry", [
    _entry(minutes_ago=11), _entry("created"), _entry(is_reminder=True), _entry(ts=""),
    _entry(actor="exec"), _entry(to_col="hq"), _entry("updated")])
def test_asking_for_a_remark_with_nothing_new_writes_none(world, entry):
    world.log(entry)
    assert asyncio.run(monitor.flush_monitor()) == {"ok": True, "fired": False}
    assert monitor._monitor_task is None


@pytest.mark.parametrize("entry", [
    _entry(), _entry("advanced"), _entry("updated", is_book=True)])
def test_asking_for_a_remark_writes_it_at_once(world, entry):
    world.log(entry)

    async def go():
        assert await monitor.flush_monitor() == {"ok": True, "fired": True}
        await asyncio.wait_for(monitor._monitor_task, 5)
    asyncio.run(go())
    assert world.stored == ["noted."]


# ── a step ticked by mistake ─────────────────────────────────────────────────

@pytest.mark.parametrize("node, kept", [
    ({"id": "n1", "label": "pack", "done": False}, False),      # ticked, then unticked
    ({"id": "n1", "label": "pack", "done": True}, True),
    ({"id": "n1", "label": "other", "done": False}, True),      # a new plan reused the id
    ({"id": "n2", "label": "pack", "done": False}, True)])
def test_a_step_unticked_again_earns_nothing(world, node, kept):
    world.cards({"id": "c1", "nudge": {"graph": {"nodes": [node]}}}, {"id": "c2"})
    world.log(_entry("advanced", node_id="n1", step="pack"))
    world.run()
    assert bool(world.stored) is kept


# ── what the model is told ───────────────────────────────────────────────────

@pytest.mark.parametrize("entry, line", [
    (_entry(), "- [R&D] moved 'a task' (hq -> archives)"),
    (_entry("updated", source="dirs", is_book=True, current_page=40, total_pages=300),
     "- [directives] updated 'a task' — now on page 40 of 300"),
    (_entry("updated", is_book=True, current_page=0), "- [R&D] updated 'a task' — now on page 0"),
    (_entry("updated", is_book=True), "- [R&D] updated 'a task'"),
    (_entry("advanced", source="x", step="pack", remaining=2),
     "- [x] advanced 'a task' — completed a sub-step (\"pack\"), 2 remaining"),
    (_entry("advanced", step="pack"),
     "- [R&D] advanced 'a task' — completed a sub-step (\"pack\")"),
    (_entry("advanced", step="pack", remaining=0),
     "- [R&D] advanced 'a task' — finished the final sub-step (\"pack\")"),
    (_entry("revived", next_due="2026-12-09T10:00"), "- [R&D] 'a task' is a recurring task; the "
     "system automatically queued its next occurrence (due 2026-12-09)")])
def test_each_change_in_words(entry, line):
    assert monitor._entry_line(entry) == line


def test_the_model_sees_the_activity_and_the_board_but_not_execs_own_changes(world, monkeypatch):
    sent = []

    class Client:
        def __init__(self):
            self.messages = self

        async def create(self, **kw):
            sent.append(kw)
            return SimpleNamespace(content=[SimpleNamespace(text="hm.")])
    monkeypatch.setattr(monitor.anthropic, "AsyncAnthropic", Client)
    world.cards({"title": "second", "column": "hq", "order": 2, "notes": "n" * 200},
                {"title": "first", "column": "hq", "order": 1},
                {"title": "a novel", "column": "rd", "is_book": True},
                {"title": "read", "column": "archives", "is_book": True})
    world.log(_entry(title="mine"), _entry(title="execs", actor="exec"))
    assert asyncio.run(world.write(START)) == "hm."
    system, said = sent[0]["system"], sent[0]["messages"][0]["content"]
    assert "'mine'" in said and "execs" not in said
    assert f"(hq):\n- first\n- second: {'n' * 120}\n\n" in system
    assert "BOOKS IN PROGRESS:\n- a novel\n\n" in system
    world.log(_entry(actor="exec"))
    assert asyncio.run(world.write(START)) == "" and len(sent) == 1     # nothing hers: no call


# ── after a restart ──────────────────────────────────────────────────────────

def test_a_restart_does_not_remark_on_the_last_change_again(world, monkeypatch):
    world.log(_entry(minutes_ago=5), _entry(minutes_ago=3))
    monkeypatch.setattr(monitor, "_monitor_last_comment_ts", monitor._init_monitor_ts())
    world.run()
    assert world.asked == []


@pytest.mark.parametrize("log", [[], [{"ts": "then"}], [{}]])
def test_a_log_without_a_time_starts_from_now(world, log):
    world.log(*log)
    assert abs(monitor._init_monitor_ts() - datetime.now(timezone.utc).timestamp()) < 5
