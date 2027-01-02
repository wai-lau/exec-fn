"""The landing page is as dark while its wheel turns as at rest (owner rule, 2026-12-30).

    .venv/bin/pytest tests/test_landing_browser.py -q
"""
import io

import pytest

pytest.importorskip("playwright.sync_api")
Image = pytest.importorskip("PIL.Image")
ImageStat = pytest.importorskip("PIL.ImageStat")

pytestmark = pytest.mark.browser

# Turn the wheel step by step for as long as the page is open.
_SPIN = """() => { window.__spin = setInterval(() => dispatchEvent(
  new WheelEvent('wheel', {deltaY: 100, cancelable: true})), 60); }"""


def _corner(page):
    """Mean grey of a corner the wheel never reaches: the ground under the whole CRT stack."""
    shot = Image.open(io.BytesIO(page.screenshot())).convert("L")
    return ImageStat.Stat(shot.crop((20, 20, 180, 180))).mean[0]


def test_the_ground_is_as_dark_while_the_wheel_turns(browser, base_url):
    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    page = ctx.new_page()
    page.goto(base_url + "/", wait_until="load")
    rest = _corner(page)
    page.evaluate(_SPIN)
    page.wait_for_function("wheelPos > 0.5")
    turning = [_corner(page) for _ in range(3)]
    page.evaluate("clearInterval(window.__spin)")
    page.wait_for_function("wheelPos === wheelTarget && !wheelRaf")
    stopped = _corner(page)
    ctx.close()
    assert rest < 35   # 46 with the punch missing
    for grey in (*turning, stopped):
        assert abs(grey - rest) < 0.5
