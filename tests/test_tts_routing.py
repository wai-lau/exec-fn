import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))

from tts_routing import (  # noqa: E402
    died_mid_utterance, merge_voices, pick_upstream, upstream_headers)


def test_pick_upstream_piper_goes_to_piper():
    assert pick_upstream({"backend": "piper", "voice": "glados"}, "home:1", "piper:1") == "piper:1"


def test_pick_upstream_kokoro_goes_home():
    assert pick_upstream({"backend": "kokoro", "voice": "nicole"}, "home:1", "piper:1") == "home:1"


def test_pick_upstream_missing_backend_defaults_home():
    assert pick_upstream({"voice": "nicole"}, "home:1", "piper:1") == "home:1"


def test_pick_upstream_non_dict_defaults_home():
    assert pick_upstream("garbage", "home:1", "piper:1") == "home:1"


def test_a_piper_voice_of_the_home_box_goes_home():
    req = {"backend": "piper", "voice": "charlie_fast"}
    assert pick_upstream(req, "home:1", "piper:1") == "home:1"
    assert pick_upstream({"backend": "piper"}, "home:1", "piper:1") == "piper:1"


def test_merge_voices_takes_glados_from_the_droplet_and_the_rest_from_home():
    piper = [{"id": "glados", "backend": "piper"}, {"id": "sneaky", "backend": "kokoro"}]
    home = [{"id": "nicole", "backend": "kokoro"}, {"id": "glados", "backend": "piper"},
            {"id": "charlie_fast", "backend": "piper", "name": "Charlie (fast)"}]
    assert [(v["id"], v["home"]) for v in merge_voices(piper, home)] == [
        ("glados", False), ("nicole", True), ("charlie_fast", True)]
    assert merge_voices(piper, home)[2]["name"] == "Charlie (fast)"
    assert [v["id"] for v in merge_voices([], home)] == ["nicole", "charlie_fast"]


# died_mid_utterance -- the proxy's terminal-frame guarantee. When a backend
# vanishes without sending {end}/{error}, /tarot's typewriter (paced off the
# audio clock) waits forever on a frame that never comes, so the proxy has to
# synthesize one. These pin WHEN it may.

class _Sock:
    """Stand-in for an upstream websocket -- identity is all that matters."""


def test_died_mid_utterance_true_when_live_conn_dies_in_flight():
    up = _Sock()
    assert died_mid_utterance({"home:1": up}, {"home:1": True}, "home:1", up) is True


def test_died_mid_utterance_false_after_clean_end():
    up = _Sock()  # {end}/{error} already cleared busy -- nothing to synthesize
    assert died_mid_utterance({"home:1": up}, {"home:1": False}, "home:1", up) is False


def test_died_mid_utterance_false_for_superseded_connection():
    stale, fresh = _Sock(), _Sock()
    # _ws_dispatch cut `stale` to start a new utterance on `fresh`; an error from
    # the stale stream would abort the utterance that replaced it.
    assert died_mid_utterance({"home:1": fresh}, {"home:1": True}, "home:1", stale) is False


def test_died_mid_utterance_false_when_conn_already_evicted():
    up = _Sock()
    assert died_mid_utterance({}, {"home:1": True}, "home:1", up) is False


def test_died_mid_utterance_isolates_per_upstream():
    home, piper = _Sock(), _Sock()
    conns = {"home:1": home, "piper:1": piper}
    busy = {"home:1": True, "piper:1": False}
    # the home box dying mid-utterance must not speak for the live piper stream
    assert died_mid_utterance(conns, busy, "home:1", home) is True
    assert died_mid_utterance(conns, busy, "piper:1", piper) is False


def test_pick_upstream_glados_goes_to_piper_whatever_the_backend_says():
    # Wai, 2026-11-25: glados never goes to the home box.
    assert pick_upstream({"voice": "glados"}, "home:1", "piper:1") == "piper:1"
    assert pick_upstream({"voice": "glados", "backend": "kokoro"}, "home:1", "piper:1") == "piper:1"


def test_upstream_headers_carry_the_gpu_mode_token(monkeypatch):
    # The home box's TTS refuses every route but /health without it.
    monkeypatch.setenv("GPU_MODE_TOKEN", "t0k")
    assert upstream_headers() == {"Authorization": "Bearer t0k"}
    monkeypatch.delenv("GPU_MODE_TOKEN")
    assert upstream_headers() == {}
