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


# Voices the droplet's piper serves. Matched by NAME as well as by backend, so
# a request that names glados but carries no (or a wrong) backend still never
# reaches the home box (owner rule, 2026-11-25: glados is always served by the
# droplet, never by the home box). The home box advertises glados too.
PIPER_VOICES = frozenset({"glados"})


def pick_upstream(req, home: str, piper: str) -> str:
    """Route one utterance to its backend's upstream. Glados (backend "piper",
    or voice "glados" whatever the backend says) is served by the always-on
    droplet container; every other voice goes to the home GPU box over the SSH
    tunnel. A non-dict request defaults home."""
    if isinstance(req, dict) and (req.get("backend") == "piper" or req.get("voice") in PIPER_VOICES):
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
    """Merge the two upstreams' voice lists: the piper voices come from the
    always-on piper upstream, everything else from the home box. Filtering each
    side by backend keeps glados authoritative on the droplet and avoids a
    duplicate if the home box also happens to advertise piper."""
    out = [v for v in piper_voices if v.get("backend") == "piper"]
    out += [v for v in home_voices if v.get("backend") != "piper"]
    return out
