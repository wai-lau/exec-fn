"""What the boards look like and what can be hit on them (WebKit / playwright).

/hq, /rd and the card dialog drawn with made-up cards at a phone's size. Every
/api call is answered here, a write is only recorded, and any other request that
is not a GET is dropped, so nothing here reads or changes the real board.

Marked `browser` so the fast smoke step skips it.

    .venv/bin/pytest tests/test_board_look_browser.py -q
"""
import json
from datetime import date, timedelta

import pytest

pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.browser

TODAY = "2026-03-04"   # a Wednesday; the page's clock is pinned to 10:00 on it
PHONE = {"width": 430, "height": 932}


def _day(n):
    return (date.fromisoformat(TODAY) + timedelta(days=n)).isoformat()


def _card(cid, **kw):
    return {"id": cid, "title": cid, "column": "hq", "category": "Self", "size": "plan",
            "order": 0, "estimated_time": 60, **kw}


class Board:
    """A page on fake data. `writes` holds every (method, path, body) it tried to send."""

    def __init__(self, browser, base_url, headers):
        self.browser, self.base, self.headers = browser, base_url, headers
        self.cards, self.writes, self.status, self.ctx = [], [], 200, None

    def _api(self, route):
        req = route.request
        path = req.url.split("/api", 1)[1].split("?")[0]
        if req.method != "GET":
            self.writes.append((req.method, path, json.loads(req.post_data or "{}")))
            route.fulfill(status=200, json={"ok": True})
        elif path == "/monitor/stream":
            route.fulfill(status=200, content_type="text/event-stream", body="\n")
        elif path in ("/hq", "/rd") and self.status != 200:
            route.fulfill(status=self.status, json={"detail": "made to fail"})
        elif path == "/hq":
            days = {_day(n): [] for n in range(7)}
            for c in self.cards:
                if c["column"] == "hq":
                    days[c["scheduled_day"]].append(c)
            route.fulfill(status=200, json={"week_start": TODAY, "days": days,
                                            "unscheduled": []})
        elif path == "/rd":
            route.fulfill(status=200, json={"cards": self.cards})
        else:
            route.fulfill(status=200, json={})

    def open(self, path, cards, viewport=None, init=None):
        self.cards = cards
        self.ctx = self.browser.new_context(extra_http_headers=self.headers,
                                            viewport=viewport or PHONE)
        pg = self.ctx.new_page()
        pg.route("**/*", lambda r: r.fallback() if r.request.method == "GET" else r.abort())
        pg.route("**/api/**", self._api)
        pg.clock.set_fixed_time(TODAY + "T10:00:00")
        if init:
            pg.add_init_script(init)
        pg.goto(self.base + path, wait_until="load")
        return pg


@pytest.fixture
def board(browser, base_url, admin_headers):
    b = Board(browser, base_url, admin_headers)
    yield b
    if b.ctx:
        b.ctx.close()


def test_dragging_a_card_onto_the_unschedule_zone_unschedules_it(board):
    """The zone covers the nav while a card is dragged, and a drop there counts."""
    pg = board.open("/hq", [_card("card-a", scheduled_day=TODAY, dir_start_min=11 * 60)])
    box = pg.locator('.dir-block[data-id="card-a"]').bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    pg.mouse.move(x, y)
    pg.mouse.down()
    pg.mouse.move(x, y + 40, steps=3)
    zone = pg.locator("#hq-unschedule").bounding_box()
    zx, zy = zone["x"] + zone["width"] / 2, zone["y"] + zone["height"] / 2
    pg.mouse.move(zx, zy, steps=5)
    assert pg.evaluate("([x, y]) => document.elementFromPoint(x, y).id", [zx, zy]) \
        == "hq-unschedule", "something is drawn over the zone"
    pg.mouse.up()
    pg.wait_for_timeout(900)   # the save goes out 600ms after the drop
    assert [w for w in board.writes if w[1] == "/hq"] == [
        ("PATCH", "/hq", {"updates": [
            {"id": "card-a", "scheduled_day": None, "order": False}]})], board.writes
    assert pg.evaluate("""() => {
        const n = document.querySelector('.exec-nav a').getBoundingClientRect();
        return !!document.elementFromPoint(n.x + n.width / 2, n.y + n.height / 2)
            .closest('.exec-nav');
    }"""), "the zone still covers the nav after the drop"
