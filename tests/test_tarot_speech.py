"""/tarot speaks while the reply is still being written (speech-series.js).

A stub voice with a FAKE series replaces tarot-voice.js: each pushed segment is
"scheduled" on a clock it owns, a little after the previous one ends, so the
reveal has real segment timing to pace against without a TTS box. Same WebKit
harness as test_tarot_progression.py.
"""
import pytest

from test_tarot_progression import open_tarot  # noqa: F401  (a fixture)
from test_tarot_progression import assert_recovered, reader_text, settle, sse, tool, txt

pytestmark = pytest.mark.browser


@pytest.fixture
def tarot(open_tarot):  # noqa: F811  (the imported fixture, by name)
    return open_tarot


# `mode` = "ok" plays every segment; "fail" errors on the first one.
def series_voice(mode: str) -> str:
    return """
window.__pushed = [];
const clock = () => performance.now() / 1000;
window.tarotVoice = {
  ready: () => true, wantsDeferredOpening: () => false,
  armOpeningUnlock: () => {}, armPersistedUnlock: () => {},
  isOn: () => true, probeHome: () => Promise.resolve(true), homeDown: () => false,
  speak: () => ({ ok:false, ended:true, error:'unused', elapsed:()=>0, duration:()=>0 }),
  speakClip: () => ({ ok:false, ended:true, error:'unused', elapsed:()=>0, duration:()=>0 }),
  series: () => {
    let end = 0;
    const ser = { segs: [], ok: true, error: null, done: false, now: clock };
    ser.push = (md, from, to) => {
      window.__pushed.push(md);
      const seg = { text: md, from, to, chunks: [], sent: performance.now(), lastChunk: 0, ended: false };
      ser.segs.push(seg);
      if (MODE === 'fail') { ser.ok = false; ser.error = 'stub tts down'; ser.done = true; return; }
      const at = Math.max(clock() + 0.05, end), d = Math.min(0.4, md.length / 400);
      end = at + d;
      seg.chunks.push([at, d]); seg.lastChunk = performance.now(); seg.ended = true;
    };
    ser.finish = () => { ser.done = true; };
    ser.abort = (r) => { ser.ok = false; ser.error = ser.error || r; ser.done = true; };
    return ser;
  },
};
""".replace("MODE", repr(mode))


REPLY = ("The Tower, upright, in the Present. Something you built is coming down. "
         "It was never as solid as it looked.")


def test_reply_is_spoken_in_segments_and_fully_revealed(tarot):
    pg = tarot(lambda r: r.fulfill(status=200, content_type="text/event-stream",
                                   body=sse(txt(REPLY[:60]), txt(REPLY[60:]))),
               voice_js=series_voice("ok"))
    settle(pg)
    assert reader_text(pg) == REPLY
    pushed = pg.evaluate("window.__pushed")
    assert "".join(pushed) == REPLY
    assert len(pushed) >= 2                    # the last sentence waited for the end
    assert_recovered(pg)


def test_a_deal_turns_flip_invite_is_never_spoken(tarot):
    body = sse(txt("The heart of it is the move. Let me set the cards.\n\n"),
               txt("When you're ready, turn the **Past**."),
               tool("deal_spread", frame="past_present_future"))
    pg = tarot(lambda r: r.fulfill(status=200, content_type="text/event-stream", body=body),
               voice_js=series_voice("ok"),
               init_script="localStorage.setItem('tarot.significator', JSON.stringify("
                           "{card_id:'queen_of_cups',name:'Queen of Cups',"
                           "image:'/tarot/cards/queen_of_cups.jpg'}));")
    pg.wait_for_function("() => !streaming && typeof spread !== 'undefined' && spread", timeout=20000)
    assert not any("turn the" in p for p in pg.evaluate("window.__pushed"))


def test_a_dead_voice_still_reveals_the_reply(tarot):
    pg = tarot(lambda r: r.fulfill(status=200, content_type="text/event-stream",
                                   body=sse(txt(REPLY))),
               voice_js=series_voice("fail"))
    settle(pg)
    assert reader_text(pg) == REPLY
    assert_recovered(pg)
