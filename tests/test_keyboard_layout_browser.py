"""The chat input sits right on the phone's keyboard: no gap, nothing covered (WebKit).

No test browser has a soft keyboard, so its effect is played through `visualViewport`. The
home-screen sizes were measured on an iPhone (the keyboard notes in api/pages.py); the two
Safari-tab cases follow from how Safari lays the keyboard over the page.

    .venv/bin/pytest tests/test_keyboard_layout_browser.py -q
"""
import pytest

pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.browser

FAKE = """() => {
  const vv = new EventTarget();
  vv.height = innerHeight; vv.width = innerWidth; vv.offsetTop = 0; vv.scale = 1;
  Object.defineProperty(window, "visualViewport", {value: vv});
  window.keyboard = (height, top) => {
    vv.height = height; vv.offsetTop = top;
    vv.dispatchEvent(new Event("resize"));
  };
}"""


# height seen above the keyboard, and how far iOS scrolled the page under it
@pytest.mark.parametrize("seen, top", [
    (359, 0),       # a Safari tab: the keyboard lies over the page
    (359, 120),     # the same, scrolled a little to show the field
    (455, 320),     # opened from the home screen: the page's end meets the keyboard
])
def test_the_input_meets_the_keyboard(browser, base_url, admin_headers, seen, top):
    page = browser.new_context(extra_http_headers=admin_headers, has_touch=True,
                               viewport={"width": 390, "height": 775}).new_page()
    try:
        page.add_init_script(f"({FAKE})()")
        page.add_init_script("Object.defineProperty(navigator, 'maxTouchPoints', {value: 5})")
        page.goto(f"{base_url}/mtg", wait_until="domcontentloaded")
        page.click("#msg-input")
        page.evaluate("([h, t]) => keyboard(h, t)", [seen, top])
        page.wait_for_timeout(600)          # the bar glides to its place
        box = page.evaluate("""() => {
            const at = s => document.querySelector(s).getBoundingClientRect();
            return {bar: at("#input-bar"), log: at("#terminal"),
                    nav: getComputedStyle(document.querySelector(".exec-nav")).visibility}; }""")
        assert abs(box["bar"]["bottom"] - (seen + top)) <= 1
        assert abs(box["log"]["bottom"] - box["bar"]["top"]) <= 1
        assert box["nav"] == "hidden"
    finally:
        page.context.close()
