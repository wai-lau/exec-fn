"""The guessed-pace typewriter (web/typewriter.js): how often it renders, and that it
always ends on the whole text (WebKit / playwright). Runs the file beside this test
on a blank page, so it needs no page of the app.

    .venv/bin/pytest tests/test_typewriter_browser.py -q
"""
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.browser

_JS = Path(__file__).resolve().parent.parent / "web" / "typewriter.js"
_TEXT = "## Title\n" + "plain words with a **bold** one and [a link](https://example.com) " * 4

# Type `text` at the panel's speed with a render that takes `cost` ms.
_TYPE = """([text, cost, cut]) => new Promise(resolve => {
  const st = { buffered: "", displayed: "", serverDone: false, cancelled: false };
  const seen = [];
  const render = shown => {
    seen.push(shown);
    const end = performance.now() + cost;
    while (performance.now() < end) { /* a slow page */ }
  };
  let ends = 0;
  const onDone = () => {
    ends += 1;
    const atEnd = seen.length;
    setTimeout(() => resolve({ seen, atEnd, ends, displayed: st.displayed }), 250);
  };
  twGuess(st, render, { speed: 5, onDone }).start();
  st.buffered = text.slice(0, cut);
  setTimeout(() => { st.buffered = text; st.serverDone = true; }, 150);
})"""


@pytest.fixture
def blank(browser):
    page = browser.new_page()
    page.add_script_tag(content=_JS.read_text())
    yield page
    page.close()


def _check_ending(out):
    assert out["seen"][-1] == out["displayed"] == _TEXT
    assert out["ends"] == 1
    assert out["atEnd"] == len(out["seen"]), "rendered again after onDone"
    lengths = [len(s) for s in out["seen"]]
    assert lengths == sorted(set(lengths)), "each render shows more than the last"


def test_a_slow_page_renders_less_often_than_once_a_character(blank):
    """A character lasts 13ms at this speed; a 30ms render must not run for each."""
    out = blank.evaluate(_TYPE, [_TEXT, 30, 40])
    _check_ending(out)
    assert len(out["seen"]) < len(_TEXT) / 2


@pytest.mark.parametrize("hidden", [True, False])
def test_the_reveal_ends_without_animation_frames(blank, hidden):
    blank.evaluate("""hidden => {
      window.requestAnimationFrame = () => 1;
      Object.defineProperty(document, "hidden", { value: hidden });
    }""", hidden)
    out = blank.evaluate(_TYPE, [_TEXT, 0, 40])
    _check_ending(out)


def test_a_hidden_tab_still_types_one_step_at_a_time(blank):
    blank.evaluate("() => Object.defineProperty(document, 'hidden', { value: true })")
    out = blank.evaluate(_TYPE, ["plain words", 0, 11])
    assert [len(s) for s in out["seen"]] == list(range(1, 12))


def test_nothing_renders_after_cancel(blank):
    before, after = blank.evaluate("""text => new Promise(resolve => {
      const st = { buffered: text, displayed: "", serverDone: true, cancelled: false };
      let n = 0;
      twGuess(st, () => { n += 1; }, { speed: 5 }).start();
      setTimeout(() => {
        st.cancelled = true;
        const at = n;
        setTimeout(() => resolve([at, n]), 300);
      }, 200);
    })""", _TEXT)
    assert before == after
