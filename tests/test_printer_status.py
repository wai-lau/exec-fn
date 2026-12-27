"""The 3D printer's status, as a guest may see it.

The page is public and the printer's own message names the file being printed and the machine's
id, so what leaves is a fixed list of fields. No printer here: the messages are made up and the
socket is a fake.
"""
import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

import printer_status  # noqa: E402
from printer_status import public_status  # noqa: E402

PUSH = {
    "CurrentStatus": [1], "MainboardID": "secret-board", "TempOfNozzle": 219.96,
    "TempTargetNozzle": 220, "TempOfHotbed": 60.04, "TempTargetHotbed": 60, "TempOfBox": 31.25,
    "PrintInfo": {"Status": 13, "CurrentLayer": 50, "TotalLayer": 200, "CurrentTicks": 900.7,
                  "TotalTicks": 3600, "Filename": "secret-gift.gcode", "TaskId": "secret-task",
                  "Progress": 3},
}


def test_a_running_print_shows_its_progress_and_nothing_private():
    out = public_status(PUSH)
    assert out == {
        "online": True, "state": "printing", "job_state": "printing", "printing": True,
        "layer": 50, "total_layers": 200, "progress": 25.0, "elapsed_s": 900, "total_s": 3600,
        "nozzle": 220.0, "nozzle_target": 220, "bed": 60.0, "bed_target": 60, "chamber": 31.2}
    assert "secret" not in json.dumps(out)


@pytest.mark.parametrize("raw", [None, {}])
def test_no_message_means_offline(raw):
    assert public_status(raw) == {"online": False}


@pytest.mark.parametrize("info, progress", [
    ({"CurrentTicks": 900, "TotalTicks": 3600}, 25.0),      # no layers: time instead
    ({"TotalLayer": 0, "TotalTicks": 0}, 0),
    ({"CurrentLayer": None, "TotalLayer": 200}, 0),
])
def test_progress_without_layers(info, progress):
    assert public_status({"PrintInfo": info})["progress"] == progress


@pytest.mark.parametrize("machine, job, printing", [
    ([0], 0, False), ([1], 0, True), ([0], 1, True), ([0], 6, False), ([0], 9, False),
    ([], 99, False), (None, None, False)])
def test_what_counts_as_printing(machine, job, printing):
    out = public_status({"CurrentStatus": machine, "PrintInfo": {"Status": job}})
    assert out["printing"] is printing
    if job in (99, None):
        assert (out["state"], out["job_state"]) == ("unknown", "unknown")


def test_each_phase_has_its_name():
    names = {n: public_status({"PrintInfo": {"Status": n}})["job_state"] for n in range(20)}
    assert {n for n, name in names.items() if name == "printing"} == {13, 19}
    assert {n for n, name in names.items() if name == "paused"} == {6, 15}
    assert {n for n, name in names.items() if name == "stopped"} == {8, 16}
    assert (names[5], names[7], names[9], names[12]) == \
        ("pausing", "stopping", "complete", "file checking")


# ── the one shared socket ────────────────────────────────────────────────────

class Socket:
    """Hands out `messages`, then stays silent. Sending anything is a failure."""

    def __init__(self, messages):
        self.messages = list(messages)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def recv(self):
        if self.messages:
            return self.messages.pop(0)
        await asyncio.sleep(3600)

    async def send(self, *_):
        raise AssertionError("the status listener must never write to the printer")


def _run(monkeypatch, connect, use):
    """Run `use(status)` on a fresh listener whose connections come from `connect(url)`."""
    urls = []

    def fake(url, **_):
        urls.append(url)
        return connect(url)
    monkeypatch.setattr(printer_status.websockets, "connect", fake)

    async def go():
        status = printer_status._Status()
        status.configure("printer:3030")
        try:
            return await use(status)
        finally:
            status._task.cancel()
    return asyncio.run(go()), urls


def test_readers_share_one_connection_and_noise_is_skipped(monkeypatch):
    noise = [b"\x00\x01", "not json", '{"Topic": "sdcp/attributes"}', '{"Status": "text"}']

    async def use(status):
        return await asyncio.gather(*(status.read() for _ in range(3)))
    got, urls = _run(monkeypatch, lambda url: Socket([*noise, json.dumps({"Status": PUSH})]), use)
    assert got == [PUSH] * 3
    assert urls == ["ws://printer:3030/websocket"]


def test_an_old_message_is_not_passed_off_as_current(monkeypatch):
    async def use(status):
        fresh = await status.read()
        status._latest_at -= printer_status._STALE_AFTER_S + 1
        return fresh, await status.read()
    got, _ = _run(monkeypatch, lambda url: Socket([json.dumps({"Status": PUSH})]), use)
    assert got == (PUSH, None)


def test_a_printer_that_is_off_reads_as_offline(monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(printer_status.asyncio, "sleep", lambda s: real_sleep(0))

    def refuse(url):
        raise OSError("connection refused")
    got, urls = _run(monkeypatch, refuse, lambda status: status.read())
    assert got is None and len(urls) > 1        # it kept trying while someone was asking


def test_after_a_quiet_spell_the_next_reader_gets_a_fresh_message(monkeypatch):
    """The connection ends when nobody asks. The first reader after that waits for it to be made
    again; it used to get the last message of the old one, too old to show: "offline"."""
    layers = iter(range(1, 10_000))

    class Chatty(Socket):
        async def recv(self):
            await asyncio.sleep(0.01)
            return json.dumps({"Status": {"PrintInfo": {"CurrentLayer": next(layers)}}})

    async def use(status):
        await status.read()
        ended = status._task
        status._last_read -= printer_status._IDLE_STOP_S + 1
        await asyncio.wait_for(ended, 5)
        status._latest_at -= printer_status._STALE_AFTER_S + 1      # time passes
        last = next(layers)
        return last, await status.read()
    (last, got), urls = _run(monkeypatch, lambda url: Chatty([]), use)
    assert got is not None and got["PrintInfo"]["CurrentLayer"] > last
    assert len(urls) == 2
