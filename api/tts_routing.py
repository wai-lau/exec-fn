"""Pure routing decisions for the TTS proxy -- stdlib only, no FastAPI/httpx.

Kept dependency-free so the dev venv (pytest + httpx, no fastapi) can import
and unit-test it without dragging the whole app graph (auth/pages/routers ->
anthropic, etc.). routes_tts.py imports these and keeps only the plumbing."""
import os

# Where the two voice backends live. Here rather than in routes_tts.py because
# tarot/voice_synth.py synthesizes server-side (the pre-generated openings, the
# nightly voice check) and must reach the same upstream without importing the
# FastAPI route module to find out where it is.
#
# Docker bridge gateway -> host loopback :8123 (the SSH tunnel to the home box).
TTS_UPSTREAM = os.environ.get("TTS_UPSTREAM", "172.17.0.1:8123")
# Always-on droplet-local piper (glados). Separate from the home GPU tunnel.
PIPER_UPSTREAM = os.environ.get("TTS_PIPER_UPSTREAM", "hosaka-piper:8123")


def upstream_headers() -> dict:
    """The home box's TTS needs the gpu-mode token on every route but /health (owner rule,
    2026-12-09: the hosaka TTS API takes the gpu-mode token). Sent to both upstreams: the
    droplet piper ignores it."""
    token = os.environ.get("GPU_MODE_TOKEN", "")
    return {"Authorization": f"Bearer {token}"} if token else {}


# The voices of the droplet's own piper. Matched by NAME: the home box has piper voices too
# (charlie_fast, 2027-01-02), and it advertises glados as well, which never goes there, whatever
# backend a request names (owner rule, 2026-11-25).
DROPLET_VOICES = frozenset({"glados"})


def pick_upstream(req, home: str, piper: str) -> str:
    """Route one utterance to its voice's upstream: glados to the always-on droplet container,
    every other voice to the home box over the SSH tunnel, piper ones included. A "piper" request
    that names no voice means glados. A non-dict request defaults home."""
    if not isinstance(req, dict):
        return home
    voice = req.get("voice")
    if voice in DROPLET_VOICES or (not voice and req.get("backend") == "piper"):
        return piper
    return home


def died_mid_utterance(conns: dict, busy: dict, url: str, upstream) -> bool:
    """True iff an upstream stream just ended while an utterance was still in
    flight on the LIVE connection for `url` -- i.e. the backend vanished without
    sending its own {end}/{error} and the proxy must synthesize one.

    Two things disqualify it. An utterance that already terminated (`busy` false)
    needs nothing. And a connection that is no longer the one cached for `url`
    was deliberately cut by _ws_dispatch to start a NEW utterance on a fresh
    socket -- synthesizing an error for that superseded stream would abort the
    utterance that replaced it."""
    return conns.get(url) is upstream and bool(busy.get(url))


def merge_voices(piper_voices: list[dict], home_voices: list[dict]) -> list[dict]:
    """One list out of the two upstreams': glados from the droplet, every other voice from the home
    box, each marked `home` (is it served there), so the page knows which one it depends on."""
    out = [{**v, "home": False} for v in piper_voices if v.get("id") in DROPLET_VOICES]
    out += [{**v, "home": True} for v in home_voices if v.get("id") not in DROPLET_VOICES]
    return out
