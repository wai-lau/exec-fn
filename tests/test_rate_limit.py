"""rate_limit: the per-IP limit the tarot and mtg chats share."""
import os
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.requests import Request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
for _k in ("API_KEY", "TURNSTILE_SITE_KEY", "TURNSTILE_SECRET"):
    os.environ.setdefault(_k, "test")  # read at import by auth

import auth  # noqa: E402
import rate_limit  # noqa: E402


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(rate_limit, "monotonic", lambda: now[0])
    return now


def _request(headers=(), client=("10.0.0.9", 1)):
    return Request({"type": "http", "client": client,
                    "headers": [(k.encode(), v.encode()) for k, v in headers]})


def test_the_limit_the_message_and_the_window(clock):
    lim = rate_limit.RateLimit()
    for _ in range(20):
        lim.take("a")
    with pytest.raises(HTTPException) as e:
        lim.take("a")
    assert (e.value.status_code, e.value.detail) == (
        429, "Too many messages. Wait a minute and try again.")
    lim.take("b")  # another caller is not affected
    clock[0] += 61
    lim.take("a")


def test_callers_who_never_return_are_swept(clock):
    lim = rate_limit.RateLimit()
    for i in range(5000):
        lim.take(f"old-{i}")
    clock[0] += 3600
    for i in range(1000):
        lim.take(f"new-{i}")
    assert len(lim._buckets) == 1000


def test_a_sweep_keeps_callers_still_inside_the_window(clock, monkeypatch):
    monkeypatch.setattr(rate_limit, "SWEEP_EVERY", 5)
    lim = rate_limit.RateLimit(max_reqs=3)
    for _ in range(3):
        lim.take("busy")
    lim.take("x")
    lim.take("y")  # sweeps
    with pytest.raises(HTTPException):
        lim.take("busy")


def test_client_ip_ignores_hops_the_caller_can_write():
    xff = ("x-forwarded-for", "6.6.6.6, 1.2.3.4")
    assert rate_limit.client_ip(_request([("x-real-ip", "9.9.9.9"), xff])) == "9.9.9.9"
    assert rate_limit.client_ip(_request([xff])) == "1.2.3.4"
    assert rate_limit.client_ip(_request()) == "10.0.0.9"
    assert rate_limit.client_ip(_request(client=None)) == "unknown"


def test_the_suite_header_skips_the_limit(clock):
    lim = rate_limit.RateLimit(max_reqs=1)
    for _ in range(5):
        lim.check(_request([("x-ratelimit-exempt", auth.RATE_EXEMPT_TOKEN)]))
    lim.check(_request())
    with pytest.raises(HTTPException):
        lim.check(_request())


def test_tarot_and_mtg_each_have_their_own_allowance():
    from mtg import routes as mtg
    from tarot import routes as tarot
    assert isinstance(mtg._limit, rate_limit.RateLimit)
    assert isinstance(tarot._limit, rate_limit.RateLimit) and tarot._limit is not mtg._limit


def test_guests_share_one_hourly_total_and_the_owner_is_not_in_it(clock):
    hour = rate_limit.GuestHour(max_msgs=3)
    owner = [_request([("cookie", f"session={auth.SESSION_TOKEN}")]),
             _request([("authorization", f"Bearer {auth.API_KEY}")])]
    for i in range(3):
        clock[0] += 60
        hour.check(_request([("x-real-ip", f"9.9.9.{i}")]))     # three addresses, one count
    for r in owner * 5:
        hour.check(r)
    for refused in (_request(), _request([("cookie", "session=made-up")]),
                    _request([("authorization", "Bearer made-up")])):
        with pytest.raises(HTTPException) as e:
            hour.check(refused)
        assert (e.value.status_code, e.value.detail) == (
            429, "Too many guest messages this hour. Try again in 58 minutes.")
    clock[0] += 3600 - 120 - 30
    with pytest.raises(HTTPException, match="Try again in 1 minute[.]"):
        hour.check(_request())
    clock[0] += 30                                              # the first one is an hour old
    hour.check(_request())
    with pytest.raises(HTTPException):
        hour.check(_request())


def test_both_paid_chats_use_the_shared_total(monkeypatch):
    import asyncio

    from mtg import routes as mtg
    from tarot import routes as tarot
    assert mtg.guest_hour is tarot.guest_hour is rate_limit.guest_hour
    assert rate_limit.guest_hour.max_msgs == 120
    full = rate_limit.deque([rate_limit.monotonic()] * 120)
    monkeypatch.setattr(rate_limit.guest_hour, "_sent", full)
    for call, body in ((mtg.api_mtg_chat, mtg.ChatBody()),
                       (tarot.api_tarot_chat, tarot.ChatBody())):
        with pytest.raises(HTTPException, match="guest messages"):
            asyncio.run(call(body, _request()))
