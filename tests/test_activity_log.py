"""The activity log under parallel writers, and what a damaged one does to its readers."""
import json
import os
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import helpers  # noqa: E402
import monitor  # noqa: E402

DAMAGED = '[{"title": "one"}, {"titl'


@pytest.fixture
def log(tmp_path, monkeypatch):
    path = tmp_path / "activity_log.json"
    monkeypatch.setattr(helpers, "_ACTIVITY_LOG", path)
    if hasattr(monitor, "_ACTIVITY_LOG"):
        monkeypatch.setattr(monitor, "_ACTIVITY_LOG", path)
    return path


def test_parallel_appends_all_survive(log):
    errors = []

    def work(n):
        for i in range(50):
            try:
                helpers._append_rd_log("updated", f"{n}-{i}")
            except Exception as e:
                errors.append(e)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len({e["title"] for e in json.loads(log.read_text())}) == 200


@pytest.mark.parametrize("bad", [DAMAGED, "", "\0\0\0", '{"a": 1}'])
def test_damaged_log_is_set_aside_and_appending_goes_on(log, bad):
    log.write_text(bad)
    helpers._append_rd_log("updated", "after")
    assert [e["title"] for e in helpers.get_rd_log()] == ["after"]
    [aside] = log.parent.glob("*unreadable*")
    assert aside.read_text() == bad
    # /api/debug/logs and exec_board glob the dated archives by this pattern
    assert not aside.match("activity_log_[0-9]*.json")


def test_two_damaged_logs_are_both_kept(log):
    for bad in ("one {", "two {"):
        log.write_text(bad)
        assert helpers.get_rd_log() == []
    assert {p.read_text() for p in log.parent.glob("*unreadable*")} == {"one {", "two {"}


def test_monitor_reads_a_damaged_log_as_empty(log):
    log.write_text(DAMAGED)
    assert monitor._recent_entries(0.0) == []
    assert not log.exists()


def test_the_log_keeps_its_newest_five_hundred(log):
    helpers._append_rd_log_batch([{"action": "updated", "title": str(i)} for i in range(502)])
    kept = [e["title"] for e in json.loads(log.read_text())]
    assert (len(kept), kept[0], kept[-1]) == (500, "2", "501")
    assert [e["title"] for e in helpers.get_rd_log(3)] == ["501", "500", "499"]
    assert len(helpers.get_rd_log()) == 20


def test_a_file_changed_on_disk_is_read_again(tmp_path, monkeypatch):
    monkeypatch.setattr(helpers, "DATA_DIR", tmp_path)
    monkeypatch.setattr(helpers, "_json_cache", {})
    assert helpers._load_json("x") == {} and helpers._load_json("x", {"notes": []}) == {"notes": []}
    path = tmp_path / "x.json"
    for i, text in enumerate(('{"a": 1}', '{"a": 2}')):
        path.write_text(text)
        os.utime(path, (1000 + i, 1000 + i))
        assert helpers._load_json("x") == json.loads(text)
