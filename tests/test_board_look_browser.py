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


# Contrast of an element's text on the card (or page) under it, WCAG style. Every
# opacity between the two counts. Colours go through a canvas pixel, so any syntax
# the browser computes to (rgb, color(srgb ...)) is read the same way.
_CONTRAST = """([sel, under]) => {
    const cx = Object.assign(document.createElement('canvas'), {width: 1, height: 1})
        .getContext('2d', {willReadFrequently: true});
    const px = c => {
        cx.clearRect(0, 0, 1, 1); cx.fillStyle = c; cx.fillRect(0, 0, 1, 1);
        return [...cx.getImageData(0, 0, 1, 1).data].map(v => v / 255);
    };
    const over = (f, a, b) => [0, 1, 2].map(i => f[i] * a + b[i] * (1 - a));
    const lum = c => c.slice(0, 3)
        .map(v => v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
        .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
    return [...document.querySelectorAll(sel)].map(el => {
        const card = under ? el.closest(under) : null;
        const b = card ? px(getComputedStyle(card).backgroundColor) : [0, 0, 0, 1];
        const bg = over(b, b[3], [0, 0, 0]);
        const f = px(getComputedStyle(el).color);
        let a = f[3];
        for (let n = el; n && n !== card; n = n.parentElement) a *= getComputedStyle(n).opacity;
        const [x, y] = [lum(over(f, a, bg)), lum(bg)].sort((p, q) => q - p);
        return Math.round((x + 0.05) / (y + 0.05) * 100) / 100;
    });
}"""


def test_times_and_notes_on_the_cards_are_readable(board):
    cats = ("Self", "Social", "Interfacing", "Hobby")
    sizes = ("wisp", "idea", "plan", "commitment")
    row = [_card(f"{c}-{s}", scheduled_day=_day(i + 1), scheduled_time="14:30", category=c,
                 size=s, recur_type="week", notes="bring the blue box")
           for i, c in enumerate(cats) for s in sizes]
    steps = [_group(f"g{i}", "Parts order", 600 + 150 * i, 60, 60, category=c, size=s)
             for i, (c, s) in enumerate(zip(cats, sizes))]
    pg = board.open("/hq", row + steps)
    pg.wait_for_selector(".dir-sub-meta")
    for sel, under, n in ((".hq-due", ".hq-card", 16), (".hq-card-notes", ".hq-card", 16),
                          (".hq-card-meta > :first-child", ".hq-card", 16),   # the repeat mark
                          (".dir-sub-meta", ".dir-sub", 4)):
        got = pg.evaluate(_CONTRAST, [sel, under])
        # 4.3 is the bright Hobby card's, with the text colour /rd uses on it
        assert len(got) == n and min(got) >= 4.25, (sel, got)


@pytest.mark.parametrize("path, drawn", [("/hq", ".hq-row"), ("/rd", ".col-list")])
def test_a_failed_first_load_says_so_and_a_tap_retries(board, path, drawn):
    board.status = 500
    pg = board.open(path, [_card("card-a", scheduled_day=_day(1))])
    line = pg.get_by_text("could not load the board, tap to retry")
    line.wait_for(timeout=5000)
    assert "(0)" not in pg.inner_text("body"), "a failed load was drawn as an empty board"
    assert pg.evaluate(_CONTRAST, [".hq-loading", ""])[0] >= 4.5
    board.status = 200
    line.click()
    pg.wait_for_selector(drawn, timeout=5000)
    assert pg.locator('[data-id="card-a"]').first.is_visible()


@pytest.mark.parametrize("path, say, sel", [("/hq", "showToast", "#hq-toast"),
                                            ("/rd", "calToast", "#rd-toast")])
def test_a_toast_clears_the_two_row_nav(board, path, say, sel):
    """Launched from the home screen the nav is two rows tall; the toast sits above it."""
    pg = board.open(path, [], init="""Object.defineProperty(
        navigator, 'standalone', {get: () => true});""")
    pg.evaluate(f"() => {say}('save failed')")
    bottom, nav = pg.evaluate("""s => [document.querySelector(s).getBoundingClientRect().bottom,
        document.querySelector('.exec-nav').getBoundingClientRect().top]""", sel)
    assert bottom < nav, f"toast ends at {bottom}, nav starts at {nav}"


def test_the_nav_in_a_phone_tab_is_two_readable_rows(board):
    """15 icons in one row were 29px wide each, under labels at 3.5:1."""
    pg = board.open("/hq", [])
    got = pg.evaluate("""() => {
        const boxes = [...document.querySelectorAll('.exec-nav a')]
            .filter(a => a.offsetHeight).map(a => a.getBoundingClientRect());
        return {rows: new Set(boxes.map(b => Math.round(b.top))).size,
                width: Math.min(...boxes.map(b => b.width)),
                left: Math.min(...boxes.map(b => b.left)),
                right: Math.max(...boxes.map(b => b.right))};
    }""")
    assert got["rows"] == 2 and got["width"] >= 40, got
    assert got["left"] >= 0 and got["right"] <= PHONE["width"], got
    assert min(pg.evaluate(_CONTRAST, [".exec-nav a", ""])) >= 4.5


def test_the_last_hours_of_the_day_scroll_clear_of_the_nav(board):
    """3 and 4 am ended behind the nav, where no scroll could bring them out."""
    pg = board.open("/hq", [])
    pg.wait_for_selector(".tl-hour-line")
    end, nav = pg.evaluate("""() => {
        document.getElementById('hq-tl-wrap').scrollTop = 1e6;
        const last = [...document.querySelectorAll('.tl-hour-line')].pop();
        return [last.getBoundingClientRect().bottom,
                document.querySelector('.exec-nav').getBoundingClientRect().top];
    }""")
    assert end < nav, f"4 am is drawn at {end}, the nav starts at {nav}"


@pytest.mark.parametrize("size", ["idea", "commitment", None])
def test_the_dialog_labels_are_readable_and_its_checkboxes_tappable(board, size):
    """On the short phone too, with the footer still inside the box."""
    card = _group("card-a", "Parts order", 630, 30, 60, size=size or "plan",
                  category="Interfacing" if size else None, notes="ask for a receipt",
                  recur_type="week", is_reminder=size == "idea")
    pg = board.open("/hq", [card], viewport={"width": 430, "height": 700})
    pg.evaluate("() => { openCardDialog('card-a', null, 'hq'); }")
    pg.wait_for_selector(".cd-ov.open")
    got = pg.evaluate("""() => {
        const seen = [...document.querySelectorAll('.cd-body label')].filter(l => l.offsetHeight);
        const bottom = s => document.querySelector(s).getBoundingClientRect().bottom;
        return {
            font: Math.min(...seen.map(l => parseFloat(getComputedStyle(l).fontSize))),
            tap: seen.filter(l => l.querySelector(':scope > input')).map(l => l.offsetHeight),
            footer: bottom('.cd-actions'), box: bottom('.cd-box'),
            nav: document.querySelector('.exec-nav').getBoundingClientRect().top,
        };
    }""")
    assert got["font"] >= 13 and min(got["tap"]) >= 36, got
    assert got["footer"] <= got["box"] <= got["nav"], got
    if size:   # an uncategorized card keeps the page's own dim green
        assert min(pg.evaluate(_CONTRAST, [".cd-body label", ".cd-box"])) >= 4.5


def test_a_due_soon_date_is_dark_on_a_bright_card_and_light_on_a_dark_one(board):
    cards = [_card(f"{c}-{s}", column="rd", due_date=_day(1), category=c, size=s)
             for c in ("Self", "Social") for s in ("plan", "wisp")]
    pg = board.open("/rd", cards)
    pg.wait_for_selector(".card-due[data-invert]")
    got = pg.evaluate("""() => Object.fromEntries([...document.querySelectorAll('.card')].map(
        c => [c.dataset.id, getComputedStyle(c.querySelector('.card-due')).color]))""")
    assert got == {f"{c}-{s}": "rgb(0, 0, 0)" if s == "plan" else "rgb(255, 255, 255)"
                   for c in ("Self", "Social") for s in ("plan", "wisp")}


@pytest.mark.parametrize("path, sel", [("/hq", ".hq-card-notes, .dir-block-notes"),
                                       ("/rd", ".card-desc")])
def test_a_note_preview_drops_stamps_and_tags(board, path, sel):
    pg = board.open(path, [
        _card("a", scheduled_day=_day(1), notes="[2026-01-01 10:00] <div>x</div>"),
        _card("b", scheduled_day=TODAY, dir_start_min=630, notes="<b>2 < 3</b> & 5 > 4"),
        _card("c", scheduled_day=_day(2), notes="[2026-01-01 10:00] <br>")])
    pg.wait_for_selector(sel)
    got = [t.strip() for t in pg.locator(sel).all_text_contents()]
    assert sorted(got) == ["2 < 3  & 5 > 4", "x"], "no line at all for a note of only markup"


def test_counts_and_message_times_are_dim_not_hidden(board):
    pg = board.open("/rd", [_card("card-a", column="rd")])
    pg.wait_for_selector(".col-hdr-label > span")
    assert min(pg.evaluate(_CONTRAST, [".col-hdr-label > span", ""])) >= 4.5
    pg.evaluate("""() => document.body.insertAdjacentHTML('beforeend',
        '<b class="msg-ts">10:00</b><b class="msg-ref">re: it</b>')""")
    assert min(pg.evaluate(_CONTRAST, [".msg-ts, .msg-ref", ""])) >= 3


def test_the_step_controls_take_a_near_miss(board):
    """5px off the delete and insert circles still hits them, and each keeps its own side."""
    pg = board.open("/hq", [_group("card-a", "Parts order", 630, 30, 60, 60)])
    pg.evaluate("() => { openCardDialog('card-a', null, 'hq'); }")
    pg.wait_for_selector(".cg-ctl")
    assert pg.evaluate("""() => [...document.querySelector('.cg-ctl').children].every(b => {
        b.scrollIntoView({block: 'center'});
        const r = b.getBoundingClientRect(), y = r.top + r.height / 2;
        return document.elementFromPoint(r.left - 5, y) === b
            && document.elementFromPoint(r.left + 9, r.top - 3) === b
            && document.elementFromPoint(r.left + 9, r.bottom + 3) === b;
    })""")


def test_reduced_motion_stops_the_pulses_and_the_slide(board, base_url):
    """/tarot's sheet is loaded onto /hq: opening /tarot itself would start a reading."""
    pg = board.open("/hq", [])
    pg.wait_for_selector("#exec-panel", state="attached")
    pg.evaluate("""href => new Promise(done => {
        document.body.insertAdjacentHTML('beforeend', `<i id="exec-bc"></i>
            <i class="spread-btn"></i><i class="voice-mute spread-btn" data-on="true"></i>
            <i class="music-btn" data-on="true"></i><i class="begin-hint"></i>
            <i class="reader-cursor"></i><i class="tarot-card" data-next="true"></i>`);
        document.head.append(Object.assign(document.createElement('link'),
            {rel: 'stylesheet', href, onload: done}));
    })""", base_url + "/tarot.css")
    moving = """() => [...document.querySelectorAll('body > i')]
        .filter(e => getComputedStyle(e).animationName !== 'none').length
        + (parseFloat(getComputedStyle(document.getElementById('exec-panel'))
            .transitionDuration) > 0)"""
    assert pg.evaluate(moving) == 8
    pg.emulate_media(reduced_motion="reduce")
    assert pg.evaluate(moving) == 0
