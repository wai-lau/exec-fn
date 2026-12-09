"""cron_health.overnight_failures: the morning's report of host-cron faults."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
import cron_health  # noqa: E402

DAY = date(2026, 11, 30)


def _log(d, job, text):
    (d / f"{DAY.isoformat()}__{job}.log").write_text(text)


def test_clean_night_reports_nothing(tmp_path):
    _log(tmp_path, "graphify", "[graphify daily] viz headroom: 8085 nodes, 67% of the 12000 ceiling\n")
    _log(tmp_path, "tarotvoice", "OK  SLOW  first_audio=4339ms\nFAIL (mode=lomo): box asleep\n")
    _log(tmp_path, "ccprobe", "sdk 0.3.265 unchanged; probe skipped\n")
    assert cron_health.overnight_failures(DAY, tmp_path) == []


def test_each_jobs_own_fault_line_is_reported(tmp_path):
    _log(tmp_path, "graphify", "ok\n[graphify daily] FAILED: this run wrote no graph.html\nmore\n")
    _log(tmp_path, "tarotvoice", "FAIL (mode=homo): no audio\n")
    _log(tmp_path, "ccprobe", "!!! TOOL DRIFT after sdk bump to 0.4.0\n")
    got = cron_health.overnight_failures(DAY, tmp_path)
    assert [g.split(":")[0] for g in got] == ["graphify", "ccprobe", "tarotvoice"]
    assert "FAILED: this run wrote no graph.html" in got[0]


def test_missing_logs_are_not_failures(tmp_path):
    assert cron_health.overnight_failures(DAY, tmp_path) == []


def test_host_root_logs_are_read_from_their_own_dir(tmp_path):
    """The security refresh and cc probe log on the host (read-only in the container)."""
    data, host = tmp_path / "cron", tmp_path / "host"
    data.mkdir()
    host.mkdir()
    _log(data, "graphify", "[graphify daily] FAILED: no graph\n")
    _log(host, "ccprobe", "!!! TOOL DRIFT after sdk bump to 0.4.0\n")
    got = cron_health.overnight_failures(DAY, [data, host])
    assert [g.split(":")[0] for g in got] == ["graphify", "ccprobe"]
