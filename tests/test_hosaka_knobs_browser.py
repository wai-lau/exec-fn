"""The voice list on /hosaka, and the sliders that follow the picked voice: its own defaults
from the list, or what was last set by hand for it (WebKit / playwright). The list is made up here.

    .venv/bin/pytest tests/test_hosaka_knobs_browser.py -q
"""
import hashlib
import json

import pytest

from conftest import API_KEY

pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.browser

PAGE = ["0.85", "0.75", "0.15"]         # what the page itself starts with
CLANK = {"exaggeration": 0.5, "cfg_weight": 0.6, "temperature": 0.3}


def _voices(clank=CLANK, speed=1.2):
    return [
        {"id": "glados", "backend": "piper", "home": False, "cb": False, "cb_params": None},
        {"id": "nicole", "backend": "kokoro", "cb": False, "cb_params": None},
        {"id": "charlie", "backend": "rvc", "cb": True, "speed": 0.9,
         "cb_params": {"exaggeration": 0.4, "cfg_weight": 0.5, "temperature": 0.3}},
        {"id": "clank", "backend": "chatterbox", "cb": True, "cb_params": clank,
         "speed": speed}]


@pytest.fixture
def hosaka(browser, base_url):
    if not API_KEY:
        pytest.skip("API_KEY not set (env or .env) — cannot mint session cookie")
    token = hashlib.sha256(f"session:{API_KEY}".encode()).hexdigest()
    ctx = browser.new_context()
    ctx.add_cookies([{"name": "session", "value": token, "url": base_url}])
    page = ctx.new_page()
    page.voices, page.health = _voices(), {"ok": True, "home": True, "piper": True}

    def answer(get):
        return lambda route: route.fulfill(content_type="application/json", body=json.dumps(get()))
    page.route("**/api/hosaka/voices", answer(lambda: page.voices))
    page.route("**/api/hosaka/health", answer(lambda: page.health))

    def load():
        page.goto(f"{base_url}/hosaka")
        page.wait_for_function("document.getElementById('tts-speak').textContent === 'Speak'")
    page.load = load
    load()
    yield page
    ctx.close()


def knobs(page):
    """The three sliders, which must also be what is shown and what is sent."""
    got = page.evaluate("""() => ["exaggeration", "cfg_weight", "temperature"].map((n) => [
        document.getElementById("tts-" + n).value,
        document.getElementById("tts-" + n + "-val").textContent, params()[n]])""")
    for value, shown, sent in got:
        assert float(value) == float(shown) == sent
    return [value for value, _, _ in got]


def move(page, name, value):
    page.locator(f"#tts-{name}").fill(value)


def pick(page, voice):
    page.locator("#tts-voice").select_option(voice)


def test_the_sliders_take_the_voices_own_defaults(hosaka):
    assert hosaka.locator("#tts-voice").input_value() == "charlie"
    assert knobs(hosaka) == PAGE            # not her own 0.4 / 0.5 / 0.3: as ever
    pick(hosaka, "clank")
    assert knobs(hosaka) == ["0.5", "0.6", "0.3"]
    pick(hosaka, "charlie")
    assert knobs(hosaka) == PAGE


def test_a_hand_set_value_stays_with_its_voice_and_survives_a_reload(hosaka):
    pick(hosaka, "clank")
    move(hosaka, "cfg_weight", "0.9")
    hosaka.evaluate("checkHealth()")        # runs every 15 s
    assert knobs(hosaka) == ["0.5", "0.9", "0.3"]
    pick(hosaka, "charlie")
    assert knobs(hosaka) == PAGE
    hosaka.load()
    assert knobs(hosaka) == PAGE
    pick(hosaka, "clank")
    assert knobs(hosaka) == ["0.5", "0.9", "0.3"]


def test_a_new_default_replaces_what_was_set_against_the_old_one(hosaka):
    pick(hosaka, "clank")
    move(hosaka, "cfg_weight", "0.9")
    hosaka.voices = _voices({**CLANK, "cfg_weight": 0.7})
    hosaka.load()
    pick(hosaka, "clank")
    assert knobs(hosaka) == ["0.5", "0.7", "0.3"]


def test_a_voice_without_these_sliders_leaves_them_alone(hosaka):
    pick(hosaka, "clank")
    pick(hosaka, "nicole")
    assert knobs(hosaka) == ["0.5", "0.6", "0.3"]
    pick(hosaka, "charlie")
    assert knobs(hosaka) == PAGE


def test_the_home_voices_going_down_and_back_lose_nothing(hosaka):
    pick(hosaka, "clank")
    move(hosaka, "temperature", "0.5")
    for home in (False, True):
        hosaka.health = {"ok": True, "home": home, "piper": True}
        hosaka.evaluate("checkHealth()")
    pick(hosaka, "clank")
    assert knobs(hosaka) == ["0.5", "0.6", "0.5"]


def test_without_storage_the_sliders_still_follow(hosaka):
    hosaka.evaluate("""() => { Storage.prototype.setItem = Storage.prototype.getItem =
        () => { throw new Error("off"); }; }""")
    pick(hosaka, "clank")
    move(hosaka, "temperature", "0.5")
    assert knobs(hosaka) == ["0.5", "0.6", "0.5"]
    pick(hosaka, "charlie")
    assert knobs(hosaka) == PAGE


def speed(page):
    value, shown, sent = page.evaluate("""() => [document.getElementById("tts-speed").value,
        document.getElementById("tts-speed-val").textContent, params().speed]""")
    assert float(value) == float(shown) == sent
    return sent


def test_a_chatterbox_voice_brings_its_own_speed_and_the_others_keep_the_pages(hosaka):
    assert speed(hosaka) == 1.1             # Charlie: the page's, not the list's 0.9
    for voice, want in (("clank", 1.2), ("nicole", 1.1), ("clank", 1.2), ("charlie", 1.1),
                        ("clank", 1.2), ("glados", 1.1)):
        pick(hosaka, voice)
        assert speed(hosaka) == want, voice


def test_a_hand_set_speed_stays_with_its_voice(hosaka):
    for voice, value in (("clank", "1.5"), ("nicole", "0.8")):
        pick(hosaka, voice)
        move(hosaka, "speed", value)
    hosaka.load()
    for voice, want in (("charlie", 1.1), ("clank", 1.5), ("nicole", 0.8)):
        pick(hosaka, voice)
        assert speed(hosaka) == want, voice


def test_a_chatterbox_voice_without_a_speed_plays_at_the_pages(hosaka):
    hosaka.voices = _voices(speed=None)
    hosaka.load()
    pick(hosaka, "clank")
    assert speed(hosaka) == 1.1


# ── the list ─────────────────────────────────────────────────────────────────
FAST = {"id": "charlie_fast", "backend": "piper", "name": "Charlie (fast)", "home": True,
        "cb": False, "cb_params": None}


def listed(page):
    return page.evaluate("""() => [...document.getElementById("tts-voice").options]
        .map((o) => [o.value, o.textContent, o.disabled])""")


def test_names_are_shown_and_a_fast_voice_is_listed_but_never_opened_on(hosaka):
    hosaka.voices = [*_voices(), FAST]
    hosaka.voices[2]["name"] = "Charlie (full sound)"
    hosaka.load()
    assert hosaka.locator("#tts-voice").input_value() == "charlie"
    assert [name for _, name, _ in listed(hosaka)] == [
        "Charlie (fast)", "Charlie (full sound)", "clank", "glados", "nicole"]
    pick(hosaka, "charlie_fast")
    assert hosaka.evaluate("[selectedBackend(), selectedIsClone()]") == ["piper", False]
    hosaka.voices = [v for v in hosaka.voices if v["id"] != "charlie"]
    hosaka.load()
    assert hosaka.locator("#tts-voice").input_value() == "clank"


def test_a_voice_that_goes_away_is_not_replaced_by_a_fast_one(hosaka):
    hosaka.voices = [*_voices(), FAST]
    hosaka.load()
    pick(hosaka, "glados")
    hosaka.health = {"ok": True, "home": True, "piper": False}
    hosaka.evaluate("checkHealth()")
    assert hosaka.locator("#tts-voice").input_value() == "charlie"


def test_with_the_home_box_off_only_glados_can_be_picked(hosaka):
    hosaka.voices = [*_voices(), FAST]
    hosaka.health = {"ok": True, "home": False, "piper": True}
    hosaka.load()
    assert [voice for voice, _, off in listed(hosaka) if not off] == ["glados"]
    assert hosaka.locator("#tts-voice").input_value() == "glados"


def test_voices_that_come_back_join_the_list_without_a_reload(hosaka):
    everything, hosaka.voices = hosaka.voices, _voices()[:1]
    hosaka.health = {"ok": True, "home": False, "piper": True}
    hosaka.load()
    assert [voice for voice, _, _ in listed(hosaka)] == ["glados"]
    hosaka.voices, hosaka.health = everything, {"ok": True, "home": True, "piper": True}
    hosaka.evaluate("checkHealth()")
    assert len(listed(hosaka)) == 4 and hosaka.locator("#tts-voice").input_value() == "charlie"
