"""/tarot: a failed turn is void and retryable, and a reading always resumes.

Same WebKit harness as test_tarot_progression.py (its fixture and helpers are
imported, not copied). Pins Wai's 2026-12-07 asks: a model error is never the
reader's words, a reload mid-interview resumes instead of starting over, and a
message the reader never answered is asked again on reload.
"""
import json

import pytest

from test_tarot_progression import open_tarot  # noqa: F401  (a fixture)
from test_tarot_progression import (
    assert_recovered, reader_text, seeded_spread, settle, sse, txt,
)

pytestmark = pytest.mark.browser


@pytest.fixture
def tarot(open_tarot):  # noqa: F811  (the imported fixture, by name)
    return open_tarot

_VOICE_OFF = "localStorage.setItem('tarot.voice', '0');"


def _seed_messages(msgs) -> str:
    return (_VOICE_OFF
            + f"localStorage.setItem('tarot.messages', {json.dumps(json.dumps(msgs))});")


def _stored(pg):
    return pg.evaluate("JSON.parse(localStorage.getItem('tarot.messages') || '[]')")


def test_error_event_is_not_reader_prose_and_retry_works(tarot):
    calls = []

    def chat(route):
        calls.append(1)
        if len(calls) == 1:
            route.fulfill(status=200, content_type="text/event-stream",
                          body=sse(txt("Half a "), {"type": "error", "detail": "Overloaded"},
                                   done=False))
        else:
            route.fulfill(status=200, content_type="text/event-stream",
                          body=sse(txt("What kept you up?")))

    pg = tarot(chat, init_script=_VOICE_OFF)
    settle(pg)
    line = pg.inner_text("#terminal .turn-failed")
    assert "Overloaded" in line and "try again" in line
    assert reader_text(pg) == ""                       # the half reply is gone
    assert not any(m["role"] == "assistant" for m in _stored(pg))
    pg.click("#terminal .turn-retry")
    pg.wait_for_function("() => !streaming && document.querySelector('.msg.assistant')")
    assert reader_text(pg) == "What kept you up?"
    opened = [m for m in pg.evaluate("messages") if m["content"].startswith("[opened")]
    assert len(opened) == 1                            # the marker went once
    assert_recovered(pg)


def test_a_refused_turn_says_how_long_to_wait(tarot):
    pg = tarot(lambda r: r.fulfill(status=429, json={"detail": "Try again in 5 minutes."}),
               init_script=_VOICE_OFF)
    settle(pg)
    assert "Try again in 5 minutes." in pg.inner_text("#terminal .turn-failed")


def test_a_stream_without_done_is_a_dropped_turn(tarot):
    pg = tarot(lambda r: r.fulfill(status=200, content_type="text/event-stream",
                                        body=sse(txt("cut"), done=False)),
                    init_script=_VOICE_OFF)
    settle(pg)
    assert "connection dropped" in pg.inner_text("#terminal .turn-failed")


def test_reload_mid_interview_resumes(tarot):
    """No Significator yet, two answers in: the page replays them and waits for
    the next answer -- it used to wipe them and start the interview over."""
    calls = []
    msgs = [
        {"role": "user", "content": "[opened /tarot; no Significator yet, no spread; time=21:00 evening]"},
        {"role": "assistant", "content": "What kept you up?"},
        {"role": "user", "content": "work"},
        {"role": "assistant", "content": "What do you build?"},
    ]
    pg = tarot(lambda r: (calls.append(1), r.fulfill(status=500, body="no")),
                    init_script=_seed_messages(msgs))
    pg.wait_for_function("() => document.querySelectorAll('.msg.assistant').length === 2")
    pg.wait_for_timeout(500)
    assert calls == []
    assert len(pg.evaluate("messages")) == 4


def test_an_unanswered_message_is_asked_again_on_reload(tarot):
    msgs = [
        {"role": "user", "content": "[opened /tarot; no Significator yet, no spread; time=21:00 evening]"},
        {"role": "assistant", "content": "What kept you up?"},
        {"role": "user", "content": "work"},
    ]
    pg = tarot(lambda r: r.fulfill(status=200, content_type="text/event-stream",
                                        body=sse(txt("What do you build?"))),
                    init_script=_seed_messages(msgs))
    pg.wait_for_function("() => !streaming && document.querySelectorAll('.msg.assistant').length === 2")
    assert [m["role"] for m in _stored(pg)] == ["user", "assistant", "user", "assistant"]


def test_a_failed_card_turn_retries_without_a_second_marker(tarot):
    calls = []

    def chat(route):
        calls.append(1)
        if len(calls) == 2:                              # the card's first try
            route.fulfill(status=500, body="boom")
        else:
            route.fulfill(status=200, content_type="text/event-stream",
                          body=sse(txt("The Fool steps off.")))

    pg = tarot(chat, init_script=seeded_spread())
    settle(pg)                                           # the opening turn
    pg.click(".tarot-card[data-position='past']")
    pg.wait_for_selector("#terminal .turn-retry", timeout=8000)
    pg.click("#card-zoom") if pg.is_visible("#card-zoom.open") else None
    pg.click("#terminal .turn-retry")
    pg.wait_for_function("() => !streaming && spread.cards[0].flipped === true", timeout=8000)
    turned = [m for m in pg.evaluate("messages") if m["content"].startswith("[turned")]
    assert len(turned) == 1
