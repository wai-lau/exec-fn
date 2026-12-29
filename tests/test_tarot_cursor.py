"""/tarot's text cursor: one filled box at the insertion point, no thin line.

Same WebKit harness as test_tarot_progression.py. What a desktop WebKit cannot
show: iOS's own caret and selection handles, which it draws outside the page.
"""
import pytest

from test_tarot_progression import open_tarot  # noqa: F401  (a fixture)
from test_tarot_progression import settle, sse, txt

pytestmark = pytest.mark.browser

_VOICE_OFF = "localStorage.setItem('tarot.voice', '0');"
_LONG = "I keep coming back to the same small room and the same closed door every night"

# The box beside the character it should cover (or follow), measured apart from
# the page's own code: `at` is an offset into the composer's first text node.
_STATE = """(at) => {
  const i = document.getElementById('msg-input'), b = document.getElementById('box-cursor');
  const box = b.getBoundingClientRect(), t = i.firstChild, r = document.createRange();
  const shown = getComputedStyle(b).display !== 'none';
  const out = {shown, char: b.textContent, line: getComputedStyle(i).caretColor,
               x: box.left, y: box.top, w: box.width, h: box.height};
  if (t && t.nodeType === 3 && t.length) {
    const end = at >= t.length;
    r.setStart(t, end ? t.length - 1 : at); r.setEnd(t, end ? t.length : at + 1);
    const c = r.getBoundingClientRect();
    out.want = {x: end ? c.right : c.left, y: c.top, w: c.width, h: c.height};
  }
  return out;
}"""
_PUT = """([from, to]) => { const t = document.getElementById('msg-input').firstChild;
  getSelection().setBaseAndExtent(t, from, t, to === null ? from : to); }"""
_EMPTY = "\u00a0"
_CLEAR = ("rgba(0, 0, 0, 0)", "transparent")


@pytest.fixture
def table(open_tarot):  # noqa: F811  (the imported fixture, by name)
    pg = open_tarot(lambda r: r.fulfill(status=200, content_type="text/event-stream",
                                        body=sse(txt("What kept you up?"))),
                    init_script=_VOICE_OFF)
    settle(pg)
    pg.click("#msg-input")
    return pg


def _put(pg, start, end=None):
    pg.evaluate(_PUT, [start, end])
    pg.wait_for_timeout(60)


def _assert_on(s):
    assert s["shown"] and s["line"] in _CLEAR, s
    for k in ("x", "y", "h", "w"):
        assert abs(s[k] - s["want"][k]) < 1, (k, s)


def test_an_empty_box_shows_the_cursor(table):
    s = table.evaluate(_STATE, 0)
    assert s["shown"] and s["line"] in _CLEAR and s["char"] == _EMPTY
    table.keyboard.type("a")
    _put(table, 0)
    over = table.evaluate(_STATE, 0)            # the same box as over a letter
    for k in ("x", "y", "w", "h"):
        assert abs(s[k] - over[k]) < 0.6, (k, s, over)
    prompt = table.locator("#input-prompt").bounding_box()
    assert abs((s["y"] + s["h"] / 2) - (prompt["y"] + prompt["height"] / 2)) < 3


def test_it_follows_typing_and_covers_the_letter_in_the_middle(table):
    table.keyboard.type("the door ")
    s = table.evaluate(_STATE, 99)
    _assert_on(s)
    assert s["char"] == _EMPTY
    _put(table, 4)
    s = table.evaluate(_STATE, 4)
    _assert_on(s)
    assert s["char"] == "d"
    table.keyboard.press("ArrowRight")
    table.wait_for_timeout(60)
    assert table.evaluate(_STATE, 5)["char"] == "o"


def test_it_follows_onto_wrapped_lines(table):
    table.set_viewport_size({"width": 390, "height": 844})
    table.keyboard.type(_LONG)
    tops = set()
    for at in range(0, len(_LONG), 3):
        _put(table, at)
        s = table.evaluate(_STATE, at)
        if s["want"]["w"]:                  # a space at the wrap has no width
            _assert_on(s)
            tops.add(round(s["y"]))
    assert len(tops) >= 2
    assert table.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # no sideways scrollbar under the text either
    assert table.evaluate("""() => { const i = document.getElementById('msg-input');
      return i.offsetHeight === i.clientHeight; }""")


def _line(pg, at=99):
    """The cursor's line in the composer (which grows upward), and its x."""
    pg.wait_for_timeout(60)
    s = pg.evaluate(_STATE, at)
    assert s["shown"], s
    top = pg.evaluate("document.getElementById('msg-input').getBoundingClientRect().top")
    return round((s["y"] - top) / 24), s["x"]


def test_new_lines_hold_the_cursor(table):
    left = _line(table)[1]
    table.keyboard.type("one")
    line, end = _line(table)
    assert line == 0 and end > left
    for n in (1, 2):
        table.keyboard.press("Shift+Enter")
        line, x = _line(table)
        assert line == n and abs(x - left) < 1
    table.keyboard.type("two")
    line, x = _line(table)
    assert line == 2 and abs(x - end) < 1
    _put(table, 3)                          # the end of "one", before the break
    line, x = _line(table)
    assert line == 0 and abs(x - end) < 1


def test_an_emoji_is_covered_whole(table):
    table.keyboard.insert_text("a\U0001F319b")
    _put(table, 1)
    assert table.evaluate(_STATE, 1)["char"] == "\U0001F319"


def test_a_long_message_never_puts_the_box_outside_the_composer(table):
    table.set_viewport_size({"width": 390, "height": 600})
    table.keyboard.insert_text(" ".join([_LONG] * 8))
    table.keyboard.type("x")                # typing scrolls to the cursor
    table.wait_for_timeout(100)
    assert table.evaluate(_STATE, 9999)["shown"]
    table.evaluate("document.getElementById('msg-input').scrollTop = 0")
    # redrawn on the next frames, which a busy computer can hold up for half a second
    table.wait_for_function(f"at => !({_STATE})(at).shown", arg=9999, timeout=5000)


def test_sending_leaves_one_cursor_in_an_empty_box(table):
    table.keyboard.type("work")
    table.keyboard.press("Enter")
    settle(table)
    table.wait_for_timeout(300)
    s = table.evaluate(_STATE, 0)
    assert s["shown"] and s["char"] == _EMPTY and s["line"] in _CLEAR


def test_a_selected_range_gets_the_browsers_own_look(table):
    table.keyboard.type("the door")
    _put(table, 0, 3)
    s = table.evaluate(_STATE, 0)
    assert not s["shown"] and s["line"] not in _CLEAR


def test_no_cursor_when_it_is_not_their_turn(table):
    for cls in ("reader-speaking", "opening-pending"):
        table.evaluate("c => document.body.classList.add(c)", cls)
        s = table.evaluate(_STATE, 0)
        assert not s["shown"] and s["line"] in _CLEAR, cls
        table.evaluate("c => document.body.classList.remove(c)", cls)
    assert table.evaluate(_STATE, 0)["shown"]
    table.evaluate("document.getElementById('msg-input').blur()")
    assert not table.evaluate(_STATE, 0)["shown"]


def test_it_blinks(table):
    seen = set()
    for _ in range(14):
        seen.add(table.evaluate(
            "getComputedStyle(document.getElementById('box-cursor')).visibility"))
        table.wait_for_timeout(100)
    assert seen == {"visible", "hidden"}
