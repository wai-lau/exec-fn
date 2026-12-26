// A reply is spoken while it is still being written: /tarot's reader, and Exec
// in its panel (exec-stream.js) since 2026-12-26.
//
// The reader used to wait for the whole reply, then synthesize all of it: a card turn
// was ~5-7s of a blinking cursor plus the voice's own start-up (measured
// 2026-12-07 on a High Priestess turn), every time. Now the first sentence goes
// to the voice the moment it is complete, and each later stretch goes when the
// one before it has been synthesized (voice-narrator.js series), so it is ready
// before the voice reaches it.
//
// Two pieces, in the page's global scope (a classic script, loaded after
// typewriter.js and before the page's own stream file):
//   speechCutter  decides what text is ready to say
//   twSeries      reveals the text in step with the segments as they play
'use strict';

// A sentence ends at . ! ? (or …), plus any closing quote, bracket or emphasis
// marker, then whitespace -- and only counts once more text follows it. The
// LAST sentence always waits for the end of the stream: it may be the deal
// turn's flip invite, which the page strips (stripDealInvite) and so must never
// have been said.
const SPEECH_SENTENCE_END = /[.!?…]["'”’)\]*_]*\s+(?=\S)|\n\s*\n(?=\S)/g;
// The first segment waits for at least this much text: a lone "Yes." starts the
// voice on a fragment and then leaves it waiting on the next.
const SPEECH_FIRST_SEG_CHARS = 40;

/** Is `text` inside something the voice must get whole or not at all: a [bracket]
 *  (Exec's answer row, a link's words) or a ``` fence? Half of one would be read out. */
function speechOpenSpan(text) {
  if ((text.match(/^```/gm) || []).length % 2) return true;
  return text.lastIndexOf('[') > text.lastIndexOf(']');
}

function speechCutter(ser) {
  let said = 0;
  function cutPoint(text) {
    SPEECH_SENTENCE_END.lastIndex = said;
    let cut = -1;
    let m;
    while ((m = SPEECH_SENTENCE_END.exec(text))) {
      const end = m.index + m[0].length;
      if (said === 0 && end < SPEECH_FIRST_SEG_CHARS) continue;
      if (!speechOpenSpan(text.slice(said, end))) cut = end;
    }
    return cut;
  }
  return {
    // `text` is everything streamed so far; it only ever grows.
    feed(text) {
      const cut = cutPoint(text);
      if (cut > said) { ser.push(text.slice(said, cut), said, cut); said = cut; }
    },
    // The reply is final (and any flip invite already stripped from it).
    end(text) {
      if (text.length > said) ser.push(text.slice(said), said, text.length);
      ser.finish();
    },
  };
}

/** Reveal `state.buffered` as the series speaks it.
 *
 * Each segment maps a slice of the text [from, to) onto its own chunks on the
 * audio clock; within a segment the shape is the usual weighted pace. Text not
 * yet in a playing segment stays hidden, so the words land with the voice. Any
 * failure -- no audio, a stall, a dead upstream -- ends at the guessed pace from
 * wherever the reveal stood, like twAudio: a reveal must never hang.
 */
function twSeries(state, render, ser, opts) {
  const o = opts || {};
  const baseMs = o.baseMs || TW_BASE_MS;
  const leadS = (o.leadMs || 0) / 1000;
  const FIRST_AUDIO_MS = o.firstAudioMs || 12000;  // a cold kokoro measured 10.3s
  const STALL_MS = 2500;         // audio drained and nothing new arriving
  const weights = new Map();     // seg -> cumulative weights of its slice
  let done = false;

  function finish() { if (!done) { done = true; if (o.onDone) o.onDone(); } }

  function bail(reason) {
    ser.abort(reason);
    twGuess(state, render, { speed: o.speed, baseMs, onDone: finish }).start();
  }

  function segSpan(seg) {
    const last = seg.chunks[seg.chunks.length - 1];
    return [seg.chunks[0][0], last[0] + last[1]];
  }

  function segTarget(seg, now) {
    const [a, b] = segSpan(seg);
    if (now < a) return seg.from;
    const frac = Math.min((now - a) / Math.max(b - a, 0.001), seg.ended ? 1 : 0.999);
    if (!weights.has(seg)) weights.set(seg, twWeights(state.buffered.slice(seg.from, seg.to), baseMs));
    const cum = weights.get(seg);
    const total = cum[cum.length - 1] || 1;
    let n = 0;
    while (n < cum.length - 1 && cum[n + 1] <= frac * total) n++;
    return seg.from + n;
  }

  // How far the text may go at audio time `now`, and whether the audio has
  // played out everything it was given.
  function target(now) {
    let t = state.displayed.length;
    for (const seg of ser.segs) {
      if (!seg.chunks.length) break;
      const [a, b] = segSpan(seg);
      if (now < a) break;
      if (!(seg.ended && now >= b)) return Math.max(t, segTarget(seg, now));
      t = Math.max(t, seg.to);
    }
    return t;
  }

  function stalled() {
    const now = performance.now();
    for (const seg of ser.segs) {
      if (!seg.sent || seg.ended) continue;
      if (!seg.chunks.length) return now - seg.sent > FIRST_AUDIO_MS;
      const [, b] = segSpan(seg);
      return ser.now() >= b && now - seg.lastChunk > STALL_MS;
    }
    return false;
  }

  function tick() {
    if (state.cancelled) return;
    if (!ser.ok) { bail(ser.error); return; }
    if (stalled()) { bail('no audio'); return; }
    // Its turn to speak is behind another utterance, maybe a minute long: show
    // the words now, and let the voice say them when it gets there.
    if (ser.waiting) { twGuess(state, render, { speed: o.speed, baseMs, onDone: finish }).start(); return; }
    const now = ser.now() + leadS;
    const n = Math.min(target(now), state.buffered.length);
    if (n > state.displayed.length) { state.displayed = state.buffered.slice(0, n); render(state.displayed); }
    const played = ser.done && ser.segs.every(s => !s.chunks.length || ser.now() >= segSpan(s)[1]);
    if (state.serverDone && played) {
      // Everything said; whatever was never spoken (a stripped invite, a lone
      // marker) arrives with it.
      if (state.displayed.length < state.buffered.length) {
        state.displayed = state.buffered;
        render(state.displayed);
      }
      finish();
      return;
    }
    requestAnimationFrame(tick);
  }

  return { start: tick };
}
