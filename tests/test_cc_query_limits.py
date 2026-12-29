"""What POST /api/cc/query lets through to the agent, and what it refuses first."""
import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")

import routes_cc  # noqa: E402

MB = 1024 * 1024


@pytest.fixture
def ask(monkeypatch):
    """The answer's status, and what reached the agent (None when nothing did)."""
    async def ready(*_a):
        return None

    async def wrap(prompt, limited=False):
        assert not limited
        return prompt
    reached = []
    monkeypatch.setattr(routes_cc, "_answer_open_step", ready)
    monkeypatch.setattr(routes_cc.exec_context, "wrap", wrap)
    monkeypatch.setattr(routes_cc.cc_client, "stream_query",
                        lambda *a: reached.append(a[:3]) or iter(()))

    def send(**body):
        class Request:
            async def json(self):
                return body
        reached.clear()
        r = asyncio.run(routes_cc.cc_query(Request()))
        return r.status_code, (reached[0] if reached else None)
    return send


def data(size):
    return {"data": "A" * size}


def test_words_an_image_or_a_file_alone_are_each_a_message(ask):
    one = [data(10)]
    assert ask(prompt="  hi  ") == (200, ("hi", [], []))
    assert ask(images=one) == (200, ("", one, []))
    assert ask(files=one) == (200, ("", [], one))
    assert ask(prompt="hi", images=one, files=one) == (200, ("hi", one, one))


@pytest.mark.parametrize("body", [{}, {"prompt": "  "}, {"images": [], "files": []},
                                  {"images": "x", "files": {"a": 1}}])
def test_nothing_to_say_is_refused(ask, body):
    assert ask(**body) == (400, None)


# (the most that is let through, one step more)
LIMITS = {
    "words": ({"prompt": "a" * 32_000}, {"prompt": "a" * 32_001}),
    "images": ({"images": [data(1)] * 4}, {"images": [data(1)] * 5}),
    "files": ({"files": [data(1)] * 4}, {"files": [data(1)] * 5}),
    "one image": ({"images": [data(5 * MB)]}, {"images": [data(5 * MB + 1)]}),
    "one file": ({"files": [data(6 * MB)]}, {"files": [data(6 * MB + 1)]}),
    "all together": ({"files": [data(5 * MB)] * 2, "images": [data(5 * MB)] * 2},
                     {"files": [data(5 * MB)] * 2 + [data(1)], "images": [data(5 * MB)] * 2}),
}


@pytest.mark.parametrize("name", LIMITS)
def test_each_limit_lets_its_last_value_through_and_no_more(ask, name):
    most, more = LIMITS[name]
    status, reached = ask(**most)
    assert status == 200 and reached
    assert ask(**more) == (413, None)


def test_an_empty_attachment_is_no_crash(ask):
    assert ask(prompt="hi", images=[None, {}], files=[None, {"name": "a"}])[0] == 200
