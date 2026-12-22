"""A made-up board behind /rd and /hq, for the browser tests.

The page and its scripts come from the live app; every `/api/*` call is answered
here from `cards`, and any other request that is not a GET is aborted, so no test
can reach the real board. EventSource and WebSocket are stubbed: the live-update
event is fired by the test itself (`exec:cards-changed`).
"""
import json
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

_STUBS = """
window.EventSource = class { close() {} };
window.WebSocket = class { close() {} send() {} };
"""

# Rebuild the open board ten times; how many more Sortables are alive afterwards.
COUNT_SORTABLES = """() => {
  let alive = 0;
  const create = Sortable.create, destroy = Sortable.prototype.destroy;
  Sortable.create = (...args) => { alive += 1; return create(...args); };
  Sortable.prototype.destroy = function () { alive -= 1; return destroy.call(this); };
  for (let i = 0; i < 10; i++) buildBoard();
  return alive;
}"""


def day(n: int = 0) -> str:
    """The board's logical day (it turns over at 4:30), n days from today."""
    return (datetime.now() - timedelta(hours=4, minutes=30) + timedelta(days=n)).date().isoformat()


def card(cid: str, column: str = "rd", **fields) -> dict:
    return {"id": cid, "title": f"card {cid}", "column": column, "order": 0, "notes": "",
            "category": "Self", "size": "idea", **fields}


class FakeBoard:
    """`sent` holds every write as (method, path, body), in order.

    `fail` maps "METHOD /path" to a status to answer with, or "drop" for a lost
    connection. A key in `hold` parks the request in `held` until `release()`.
    """

    def __init__(self, page, cards):
        self.page, self.cards = page, cards
        self.sent, self.fail, self.hold, self.held = [], {}, set(), []
        self.parsed_date = None
        self.todos = []
        page.add_init_script(_STUBS)
        page.route("**/*", self._route)

    def by_id(self, cid):
        return next(c for c in self.cards if c["id"] == cid)

    def patches(self, path="/api/rd"):
        return [body for method, p, body in self.sent if (method, p) == ("PATCH", path)]

    def release(self):
        self.hold.clear()
        while self.held:
            self._answer(self.held.pop(0))

    def _route(self, route):
        path = urlparse(route.request.url).path
        if not path.startswith("/api/"):
            return route.fallback() if route.request.method == "GET" else route.abort()
        if f"{route.request.method} {path}" in self.hold:
            return self.held.append(route)
        return self._answer(route)

    def _answer(self, route):
        req = route.request
        path, key = urlparse(req.url).path, f"{req.method} {urlparse(req.url).path}"
        body = json.loads(req.post_data) if req.post_data else None
        if req.method != "GET":
            self.sent.append((req.method, path, body))
        failure = self.fail.get(key)
        if failure == "drop":
            return route.abort()
        if failure:
            return route.fulfill(status=failure, content_type="application/json", body="{}")
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(self._reply(key, body, parse_qs(urlparse(req.url).query))))

    def _reply(self, key, body, query):
        if key in ("PATCH /api/rd", "PATCH /api/hq"):
            for change in body.get("cards") or body.get("updates") or []:
                self.by_id(change["id"]).update(change)
        if key == "GET /api/rd":
            return {"columns": ["rd", "hq", "archives", "exile"], "cards": self.cards}
        if key == "GET /api/hq":
            return self._week((query.get("start") or [day()])[0])
        if key == "POST /api/parse_date":
            return {"iso": self.parsed_date}
        if key == "GET /api/todos":
            return {"items": self.todos}
        return {}

    def _week(self, start):
        first = datetime.fromisoformat(start)
        days = {(first + timedelta(days=i)).date().isoformat(): [] for i in range(7)}
        loose = []
        for c in sorted(self.cards, key=lambda c: c["order"]):
            if c["column"] == "hq":
                days.get(c.get("scheduled_day"), loose).append(c)
        return {"week_start": start, "days": days, "unscheduled": loose}


def open_board(browser, base_url, headers, name, cards, **ctx):
    """(page, board) with /rd or /hq open and its made-up cards drawn."""
    page = browser.new_context(extra_http_headers=headers, **ctx).new_page()
    board = FakeBoard(page, cards)
    page.goto(f"{base_url}/{name}", wait_until="domcontentloaded")
    page.wait_for_selector("#board .col" if name == "rd" else "#hq-board .hq-col")
    return page, board
