"""Exec's words show, and are spoken, while the reply is still being written.

The sidecar sends a reply's pieces as `text_delta` and the finished block as `text`
(claude-box/deltas.mjs). The query's stream is held open here and fed one frame at a time, so a test
can look at the panel in the MIDDLE of a reply; the fake player "plays" each utterance for 0.2 s.
"""
import pytest

pytest.importorskip("playwright.sync_api")

pytestmark = pytest.mark.browser

_PAGE = """
try { localStorage.setItem('exec.voice', VOICE); } catch (e) {}
window.__said = []; window.__posts = [];
const enc = new TextEncoder(), real = window.fetch.bind(window);
window.__frame = (f) => window.__out.enqueue(enc.encode('data: ' + JSON.stringify(f) + '\\n\\n'));
window.__end = () => { window.__frame({type: 'done', turns: 1, ms: 10}); window.__out.close(); };
window.fetch = (url, opt) => {
  const u = String(url);
  if (u.includes('/api/cc/') && opt && opt.method === 'POST') window.__posts.push(u);
  if (u.includes('/api/cc/warm')) return Promise.resolve(new Response('{}'));
  if (!u.includes('/api/cc/query')) return real(url, opt);
  const body = new ReadableStream({ start(c) {
    window.__out = c;
    opt.signal.addEventListener('abort', () => c.error(opt.signal.reason));
  } });
  return Promise.resolve(new Response(body, { headers: { 'content-type': 'text/event-stream' } }));
};
const clock = () => performance.now() / 1000;
let end = 0;
window.HosakaAudio = { createPlayer: () => ({
  unlock() {}, flush() { end = 0; }, setVolume() {}, now: clock, isUnlocked: () => true,
  gestureUnlocked: () => true, elapsed: () => 0, audioDuration: () => 0.3,
  speak(req) {
    window.__said.push(req.input);
    if (!req.append && clock() < end) window.__cut = true;   // talked over the last one
    const at = Math.max(clock(), end); end = at + 0.2;
    if (req.onSchedule) req.onSchedule(at, 0.2);
    setTimeout(() => req.onStatus({ type: 'end' }), 10);
    return Promise.resolve();
  } }) };
"""


@pytest.fixture
def panel(browser, base_url, admin_headers):
    contexts = []

    def _open(voice=False):
        ctx = browser.new_context(extra_http_headers=admin_headers)
        contexts.append(ctx)
        pg = ctx.new_page()
        pg.add_init_script(_PAGE.replace("VOICE", "'1'" if voice else "'0'"))
        pg.route("**/hosaka-audio.js*", lambda r: r.fulfill(
            status=200, content_type="application/javascript", body=""))
        for path, body in (("exec-history", '{"messages":[],"monitorTotal":0}'),
                           ("health*", '{"ok":true,"busy":false,"authed":true}'),
                           ("title*", "{}"), ("limits*", '{"ok":false}'),
                           ("interrupt", '{"ok":true,"stopped":true}')):
            pg.route(f"**/api/cc/{path}", lambda r, _q, b=body: r.fulfill(
                status=200, content_type="application/json", body=b))
        pg.goto(f"{base_url}/rd", wait_until="domcontentloaded")
        pg.click("#exec-bubble")
        pg.wait_for_selector("#exec-panel.open", timeout=4000)
        if voice:
            pg.evaluate("() => execVoice.unlock()")   # the tap that opened the session
        return pg

    yield _open
    for c in contexts:
        c.close()


def _send(pg, text="hi"):
    pg.evaluate("() => { window.__out = null; }")
    pg.fill("#exec-minput", text)
    pg.keyboard.press("Control+Enter")
    pg.wait_for_function("() => window.__out")


def _frame(pg, kind, text, **extra):
    pg.evaluate("f => window.__frame(f)", {"type": kind, "text": text, **extra})


def _reply(pg):
    return pg.evaluate("() => [...document.querySelectorAll('#exec-term .msg.assistant .msg-body')]"
                       ".map(e => e.innerText.trim()).join('|')")


def _wait_reply(pg, text):
    pg.wait_for_function(
        "t => [...document.querySelectorAll('#exec-term .msg.assistant .msg-body')]"
        ".map(e => e.innerText.trim()).join('|') === t", arg=text, timeout=6000)


def _wait_idle(pg):
    pg.wait_for_function("() => execStreaming === false && !execVoice.isSpeaking()", timeout=6000)


def test_words_show_before_the_block_ends_and_are_not_doubled(panel):
    pg = panel()
    _send(pg)
    _frame(pg, "text_delta", "", first=True)
    _frame(pg, "text_delta", "Moved to ")
    _wait_reply(pg, "Moved to")
    _frame(pg, "text_delta", "Friday.")
    _frame(pg, "text", "Moved to Friday.")
    pg.evaluate("() => window.__end()")
    _wait_idle(pg)
    assert _reply(pg) == "Moved to Friday."


def test_a_restarted_block_replaces_its_first_half(panel):
    pg = panel()
    _send(pg)
    _frame(pg, "text", "One. ")
    _frame(pg, "text_delta", "", first=True)
    _frame(pg, "text_delta", "Half a sen")
    _frame(pg, "text_delta", "", first=True)
    _frame(pg, "text_delta", "Two.")
    _wait_reply(pg, "One. Two.")
    pg.evaluate("() => window.__end()")
    _wait_idle(pg)
    assert _reply(pg) == "One. Two."


FIRST = "The blue widget moved to the second shelf, on the left."
ROW = "[card=c1 | Got it. | Not yet]"


def test_the_first_sentence_is_spoken_before_the_reply_ends(panel):
    pg = panel(voice=True)
    _send(pg)
    _frame(pg, "text_delta", "", first=True)
    _frame(pg, "text_delta", FIRST + " It fits there, ")
    pg.wait_for_function("() => window.__said.length === 1", timeout=3000)
    assert pg.evaluate("() => execStreaming") is True
    assert pg.evaluate("() => window.__said[0]") == FIRST
    _frame(pg, "text_delta", "just about.\n\n[card=c1 | Got it. ")   # cut inside the answer row
    _frame(pg, "text_delta", "| Not yet]")
    _frame(pg, "text", f"{FIRST} It fits there, just about.\n\n{ROW}")
    pg.evaluate("() => window.__end()")
    _wait_idle(pg)
    assert " ".join(pg.evaluate("() => window.__said")) == f"{FIRST} It fits there, just about."
    assert _reply(pg).startswith(f"{FIRST} It fits there, just about.")


def test_a_reply_waits_behind_a_line_already_being_said(panel):
    pg = panel(voice=True)
    _send(pg)
    pg.evaluate("() => execVoice.speak('A nudge.')")
    _frame(pg, "text_delta", FIRST + " Next.", first=True)
    _wait_reply(pg, f"{FIRST} Next.")          # shown at once, not held for its turn
    _frame(pg, "text", FIRST + " Next.")
    pg.evaluate("() => window.__end()")
    _wait_idle(pg)
    pg.wait_for_function("() => window.__said.length >= 2", timeout=3000)
    assert " ".join(pg.evaluate("() => window.__said")) == f"A nudge. {FIRST} Next."
    assert not pg.evaluate("() => window.__cut")


def test_an_interrupted_reply_gives_the_speaker_back(panel):
    pg = panel(voice=True)
    _send(pg)
    _frame(pg, "text_delta", FIRST + " And then", first=True)
    pg.wait_for_function("() => window.__said.length === 1", timeout=3000)
    _send(pg, "stop")
    pg.evaluate("() => window.__end()")
    _wait_idle(pg)
    pg.evaluate("() => execVoice.speak('Still here.')")
    pg.wait_for_function("() => window.__said.includes('Still here.')", timeout=3000)


def test_opening_the_panel_starts_the_agent(panel):
    pg = panel()
    assert [u for u in pg.evaluate("() => window.__posts") if u.endswith("/api/cc/warm")]
