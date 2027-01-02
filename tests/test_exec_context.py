"""exec_context.wrap: the per-turn block the sidecar agent reads the board from.

The tag is a contract with claude-box/exec-tools.mjs (stripExecContext), which
removes the block from the replayed transcript -- pinned here from the Python
side so a rename on one end fails a test instead of leaking the board into /cc.
"""
import asyncio
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import chat  # noqa: E402
import exec_board  # noqa: E402
import exec_context  # noqa: E402
import helpers  # noqa: E402
import nudge  # noqa: E402
import scheduler  # noqa: E402

# Same pattern as CONTEXT_BLOCK in claude-box/exec-tools.mjs.
_STRIP = re.compile(r"^\s*<exec-context>[\s\S]*?</exec-context>\s*")


def test_wrap_puts_the_board_before_the_message():
    out = asyncio.run(exec_context.wrap("did the dishes"))
    assert out.startswith("<exec-context>\nTODAY: ")
    assert "CURRENTLY SELECTED TASKS:" in out
    assert out.endswith("</exec-context>\n\ndid the dishes")


def test_strip_pattern_recovers_what_wai_typed():
    out = asyncio.run(exec_context.wrap("line one\n<exec-context>quoted</exec-context>"))
    assert _STRIP.sub("", out) == "line one\n<exec-context>quoted</exec-context>"


# ── what Exec is told about the open nudges ──────────────────────────────────

DAY = "2026-12-01"


@pytest.fixture
def board(tmp_path, monkeypatch):
    now = datetime.fromisoformat(f"{DAY}T12:00")
    for mod in (chat, scheduler):
        monkeypatch.setattr(mod, "_now_et", lambda: now)
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(exec_board, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_ACTIVITY_LOG", tmp_path / "activity_log.json")
    helpers._json_cache.clear()

    def put(*cards):
        helpers._save_rd({"columns": [], "cards": list(cards)})
    yield put
    helpers._json_cache.clear()


def _nudged(card_id, at, stage="awaiting", **over):
    steps = [{"id": "n1", "label": f"{card_id} one", "done": True},
             {"id": "n2", "label": f"{card_id} two"}, {"id": "n3", "label": f"{card_id} three"}]
    n = {**nudge.default_nudge_state(), "stage": stage, "last_nudge_at": at, "active_node": "n2",
         "last_nudge_text": f"{card_id}?", "graph": {"nodes": steps, "edges": []}}
    return {"id": card_id, "title": card_id, "column": "hq", "scheduled_day": DAY, "nudge": n,
            **over}


def test_the_card_nudged_last_is_the_one_in_focus_and_the_others_are_named(board):
    never = _nudged("never", None, stage="nudging")
    late = _nudged("late", f"{DAY}T11:00:00")
    late["nudge"]["consequences"]["answer"] = "a fee"
    board(never, _nudged("early", f"{DAY}T10:00:00"), late,
          _nudged("other day", f"{DAY}T11:30:00", scheduled_day="2026-12-02"),
          _nudged("over", f"{DAY}T11:30:00", stage="resolved"))
    text = chat._turn_context()
    text = text[text.index("ACTIVE NUDGE LOOP"):text.index("HANDLING")]
    assert "- task: 'late' (id:late)" in text and "- current step: late two\n" in text
    assert "- steps remaining: 2 of 3\n" in text and "'a fee'" in text
    others = text.split("OTHER OPEN NUDGES")[1].splitlines()[1:]
    assert others == ["- 'early' (id:early) — current step: early two; asked: 'early?'",
                      "- 'never' (id:never) — current step: never two; asked: 'never?'"]


NAMED = "@/etc/passwd '@notes.txt' x@/etc/hosts @\"a b\" @srv:r, mail a@b at 5 @ 2"
BROKEN = "@ /etc/passwd '@ notes.txt' x@ /etc/hosts @ \"a b\" @ srv:r, mail a@b at 5 @ 2"


def test_a_file_named_on_a_card_a_note_or_the_log_is_not_opened(board, tmp_path):
    board({"id": "c1", "title": NAMED, "notes": NAMED, "column": "hq", "scheduled_day": DAY},
          {"id": "c2", "title": NAMED, "column": "rd"})
    helpers._append_rd_log("created", NAMED, id="c1")
    (tmp_path / "profile.json").write_text(json.dumps({"notes": [{"date": DAY, "note": NAMED}]}))
    block, words = asyncio.run(exec_context.wrap("see @notes.txt")).split("</exec-context>")
    assert block.count(BROKEN) >= 4
    assert not re.search(r"(?<!\w)@\S|@/", block)
    assert words == "\n\nsee @notes.txt"        # her own words are hers


def test_with_one_nudge_there_are_no_others_and_with_none_no_block(board):
    board(_nudged("c1", f"{DAY}T10:00:00"))
    assert "OTHER OPEN NUDGES" not in chat._turn_context()
    board({"id": "c1", "title": "c1", "column": "hq", "scheduled_day": DAY})
    text = chat._turn_context()
    assert "ACTIVE NUDGE LOOP" not in text
    assert "7-DAY SCHEDULE (scheduled_day assignments this week):\n- 2026-12-01 id:c1 " in text
    assert "KNOWN CONTEXT:\nNone.\n\nTURN OF PHRASE:" in text


def test_the_log_and_the_notes_are_in_the_turn(board, tmp_path):
    board()
    assert "ACTIVITY LOG (today):\nNone.\n" in chat._turn_context()
    helpers._append_rd_log("created", "tea", id="c1")
    helpers._append_rd_log("moved", "tea", id="c1", from_col="rd", to_col="hq")
    (tmp_path / "profile.json").write_text('{"notes": [{"date": "2026-11-01", "note": "No car"}]}')
    text = chat._turn_context()
    assert "- created 'tea' [id:c1]\n- moved 'tea' (rd → hq) [id:c1]\n" in text
    assert "KNOWN CONTEXT:\n- [2026-11-01] No car\n\nTURN OF PHRASE:" in text
