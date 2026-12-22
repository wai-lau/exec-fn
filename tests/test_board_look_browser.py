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


def _group(cid, title, start, *mins, **kw):
    """A card with a breakdown: one step per number of minutes, the last its event."""
    nodes = [{"id": f"{cid}-{i}", "label": "compare the prices", "est_min": m,
              "created_at": str(i), "is_event_start": i == len(mins) - 1}
             for i, m in enumerate(mins)]
    return _card(cid, title=title, scheduled_day=TODAY, dir_start_min=start,
                 nudge={"active_node": f"{cid}-0", "graph": {"nodes": nodes, "edges": []}}, **kw)


def test_a_breakdown_title_stays_inside_its_spine(board):
    """A short card clips a long title at its end: the first word is still there."""
    title = "Collect the framed poster from the shop across the river"
    pg = board.open("/hq", [_group("short", title, 630, 15, 25),
                            _group("long", title, 720, 60, 120, size="idea")])
    pg.wait_for_selector(".dir-spine-title")
    out = pg.evaluate("""() => [...document.querySelectorAll('.dir-spine-title')].map(t => {
        const inside = (a, b) => a.top >= b.top - 2 && a.bottom <= b.bottom + 2
                              && a.left >= b.left - 2 && a.right <= b.right + 2;
        const first = document.createRange();
        first.setStart(t.firstChild, 0); first.setEnd(t.firstChild, 1);
        const box = t.getBoundingClientRect();
        return [inside(box, t.parentElement.getBoundingClientRect()),
                inside(first.getBoundingClientRect(), box)];
    })""")
    assert out == [[True, True], [True, True]], "[title in spine, first letter in title]"


def test_overlapping_breakdowns_leave_the_step_readable(board):
    """Side by side on a phone, the step keeps most of the card's width."""
    pg = board.open("/hq", [_group("one", "Parts order", 630, 60, 90),
                            _group("two", "Repot the plants", 660, 60, 90),
                            _group("alone", "Call the shop", 900, 60, 60)])
    pg.wait_for_selector(".dir-task")
    w = pg.evaluate("""() => Object.fromEntries(
        [...document.querySelectorAll('.dir-group')].map(g => [g.dataset.id,
            ['.dir-task', '.dir-spine'].map(s => g.querySelector(s).offsetWidth)]))""")
    assert w["one"][0] >= 48 and w["two"][0] >= 48, w
    assert w["alone"][1] == 40, "a card with the column to itself keeps its wide spine"
