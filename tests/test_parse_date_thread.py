"""POST /api/parse_date must not hold the event loop while the model answers."""
import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth/routers

import anthropic  # noqa: E402

import card_llm  # noqa: E402
import routes_api  # noqa: E402


class _Request:
    async def json(self):
        return {"text": "friday", "size": "idea", "estimated_minutes": 30}


def test_other_work_runs_during_the_call(monkeypatch):
    done = []

    def slow_model(text, size=None, estimated_minutes=None):
        time.sleep(0.3)
        done.append("model")
        return "2026-12-25"

    monkeypatch.setattr(routes_api, "parse_date_natural", slow_model)

    async def other_request():
        await asyncio.sleep(0.05)
        done.append("other")

    async def both():
        return (await asyncio.gather(routes_api.api_parse_date(_Request()), other_request()))[0]

    assert asyncio.run(both()) == {"iso": "2026-12-25"}
    assert done == ["other", "model"]


def test_a_stalled_call_gives_up_in_seconds(monkeypatch):
    seen = {}

    class Stop(Exception):
        pass

    def client(**kwargs):
        seen.update(kwargs)
        raise Stop

    monkeypatch.setattr(anthropic, "Anthropic", client)
    try:
        card_llm.parse_date_natural("friday")
    except Stop:
        pass
    assert seen == {"timeout": 20}
