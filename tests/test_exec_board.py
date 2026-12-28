"""exec_board: which cards Exec sees each turn.

All of rd + hq; archives/exile only when the latest logged move there is inside
the 7-day window AND the card is still in that column. Logs are read from
today's file plus the dated rotations, id first, title as the fallback for the
exile tool's older id-less entries.
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import exec_board  # noqa: E402
import scheduler  # noqa: E402

NOW = datetime(2026, 9, 28, 18, 0, tzinfo=timezone.utc)


def _ago(days: float) -> str:
    return (NOW - timedelta(days=days)).isoformat()


def _card(i, col, title=None):
    return {"id": f"card-{i}", "title": title or f"t{i}", "column": col, "order": i}


def test_window_and_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(exec_board, "DATA_DIR", tmp_path)
    (tmp_path / "activity_log_20260924.json").write_text(json.dumps([
        {"ts": _ago(4), "action": "moved", "id": "card-3", "to_col": "archives"},
        {"ts": _ago(4), "action": "moved", "title": "old exile", "to_col": "exile"},
    ]))
    (tmp_path / "activity_log_20260901.json").write_text(json.dumps([
        {"ts": _ago(27), "action": "moved", "id": "card-4", "to_col": "archives"},
    ]))
    (tmp_path / "activity_log.json").write_text(json.dumps([
        {"ts": _ago(0.1), "action": "moved", "id": "card-6", "to_col": "archives"},
    ]))
    monkeypatch.setattr(exec_board, "datetime", _Frozen)
    cards = [
        _card(1, "rd"), _card(2, "hq"),
        _card(3, "archives"),              # in window -> shown
        _card(4, "archives"),              # 27 days ago -> not shown
        _card(5, "exile", "old exile"),    # id-less entry, matched by title
        _card(6, "rd"),                    # archived today, then revived -> rd only
    ]
    out = exec_board.board_sections(cards)
    sel, ideas, done, dropped = out.split("\n\n")
    assert "card-2" in sel
    assert "card-1" in ideas and "card-6" in ideas
    assert "card-3" in done and "card-4" not in done and "card-6" not in done
    assert "card-5" in dropped


def test_unreadable_log_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(exec_board, "DATA_DIR", tmp_path)
    (tmp_path / "activity_log.json").write_text("{not json")
    assert exec_board.recent_moves(NOW) == {}


class _Frozen(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW


def test_the_latest_move_counts_whichever_file_it_is_in(tmp_path, monkeypatch):
    monkeypatch.setattr(exec_board, "DATA_DIR", tmp_path)

    def move(card, col, days, **over):
        return {"ts": _ago(days), "action": "moved", "id": card, "to_col": col, **over}
    (tmp_path / "activity_log_20260920.json").write_text(json.dumps([    # rotated 8 days ago
        {"action": "created", "id": "a"}, move("a", "hq", 6.9), move("late", "archives", 6.9),
        move("old", "archives", 7.1), move("twice", "exile", 6.5),
        move("after", "exile", 6.4)]))
    (tmp_path / "activity_log_20260927.json").write_text("[broken")
    (tmp_path / "activity_log_20260928.json").write_text(json.dumps([
        move("twice", "archives", 1), move("twice", "exile", 3), move(None, "exile", 1)]))
    (tmp_path / "activity_log_20260927_copy.json").write_text(json.dumps([
        move("copy", "archives", 1)]))
    (tmp_path / "activity_log.json").write_text(json.dumps([move("now", "exile", 0)]))
    assert exec_board.recent_moves(NOW) == {
        "late": ("archives", _ago(6.9)), "after": ("exile", _ago(6.4)),
        "twice": ("archives", _ago(1)), "now": ("exile", _ago(0))}


def test_finished_cards_come_newest_first():
    moves = {"card-1": ("archives", "2026-09-26"), "card-2": ("archives", "2026-09-28"),
             "card-3": ("exile", "2026-09-28")}
    cards = [_card(i, "archives") for i in (1, 2, 3)]
    assert [c["id"] for c in exec_board._recent(cards, moves, "archives")] == ["card-2", "card-1"]


def _planned(i, day, col="hq", **over):
    return {**_card(i, col), "scheduled_day": day, **over}


def test_the_week_lists_what_is_planned_and_not_what_is_done(monkeypatch):
    monkeypatch.setattr(exec_board, "logical_today_iso", lambda: "2026-12-01")
    cards = [_planned(1, "2026-12-07"), _planned(2, "2026-12-08"), _planned(3, "2026-11-30"),
             _planned(4, "2026-12-01", scheduled_time="18:00", size="plan"),
             _planned(5, "2026-12-01", "archives"), _planned(6, "2026-12-02", "exile"),
             _planned(7, "2026-12-03", "rd"), _planned(8, None)]
    assert exec_board.week_schedule(cards).splitlines() == [
        "- 2026-12-01 18:00 id:card-4 [plan] t4", "- 2026-12-03 id:card-7 [idea] t7",
        "- 2026-12-07 id:card-1 [idea] t1"]
    assert exec_board.week_schedule([]) == "None."


def test_after_midnight_the_day_still_running_is_on_the_week(monkeypatch):
    monkeypatch.setattr(scheduler, "_now_et", lambda: datetime(2026, 12, 2, 0, 30))
    assert "card-1" in exec_board.week_schedule([_planned(1, "2026-12-01")])
