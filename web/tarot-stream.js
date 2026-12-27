// /tarot reader-turn streaming: streamResponse() drives the LLM fetch + the
// audio-synced / guessed-pace typewriter (createTypewriter). Same global scope
// as tarot-view.js / tarot-voice.js / tarot-chat.js (loaded in order via
// <script>, not modules); only ever called at runtime by autoTrigger.

// The reader's binding to the shared reveal engine (typewriter.js): both modes
// live there now, since the Exec panel and /cc narrate with the same rules.
// Only the render target and the reader's pace are tarot's.
//
//   guessed()   SILENT mode — the weighted per-character pace.
//   audio(ctl)  VOICE mode  — the same weights rescaled to the measured audio,
//               so the text lands with the voice saying it.
//
// The state object is shared and mutable by contract: the caller appends to
// `buffered` and sets `serverDone`, the engine owns `displayed`.
function createTypewriter(st, body, cur) {
  // The reader's pace. The chat surfaces run the same engine at 5 -- a reading
  // is paced to be listened to.
  const SPEED = 1.25;
  // Voice mode runs the reveal this many ms of audio AHEAD of the narrator, so
  // the words land a beat before they are spoken rather than exactly on them.
  // Small on purpose: far enough to stop the text feeling like it is lagging
  // the voice, near enough that they are still plainly the same sentence.
  const LEAD_MS = 350;
  function render() {
    body.innerHTML = renderText(st.displayed);
    (body.lastElementChild || body).appendChild(cur);
    terminal.scrollTop = terminal.scrollHeight;
  }
  return {
    guessed: () => twGuess(st, render, { speed: SPEED }).start(),
    audio: (ctl) => twAudio(st, render, ctl, { speed: SPEED, leadMs: LEAD_MS }).start(),
    series: (ser, onDone) => twSeries(st, render, ser, { speed: SPEED, leadMs: LEAD_MS, onDone }).start(),
  };
}

// Apply one SSE tool_call. Pushes any held sys notes into `pendingSys`; returns
// a spread frame string when this is a successful deal_spread, else null.
function handleToolCall(data, pendingSys) {
  if (data.name === 'set_significator' && data.input?.card_id) {
    const cid = data.input.card_id;
    if (significator) {
      pendingSys.push(`[ set_significator ignored: Significator already locked (${significator.name}) ]`);
    } else if (data.count === 0) {
      pendingSys.push(`[ set_significator failed: ${cid} (not a court card) ]`);
    } else {
      const c = courtList().find(x => x.card_id === cid);
      if (c) {
        significator = {card_id: c.card_id, name: c.name, image: c.image};
        localStorage.setItem(LS_SIG, JSON.stringify(significator));
        renderSigCard();
      }
      pendingSys.push(`[ Significator set: ${c?.name || cid} ]`);
    }
    return null;
  }
  if (data.name === 'deal_spread') {
    if (spread) pendingSys.push('[ deal_spread ignored: spread already dealt ]');
    else if (data.count === 0) pendingSys.push('[ deal_spread error — reader will retry ]');
    // success: no sys note — the '[drew a ...]' event marker announces the deal.
    else return data.input?.frame || 'past_present_future';
    return null;
  }
  const label = data.input?.card_id ? `card lookup — ${data.input.card_id}` : `${data.name} — ${data.count}`;
  pendingSys.push(`[ ${label} ]`);
  return null;
}

// No byte from the server for this long = the turn is dead. Opus can think for
// a while before its first word, and a Major's lookup adds a second round, so
// this is generous; without it a stalled stream held the cursor blinking,
// typing and Reset locked, for as long as the SDK's own 10-minute timeout.
const TAROT_IDLE_MS = 45000;

// Read the turn's SSE into `st.buffered`, feeding tool calls to
// handleToolCall. Throws on a server `error` event, a stream that ends without
// its `done`, or TAROT_IDLE_MS of silence. Returns the dealt frame, if any.
async function readTurn(st, pendingSys, onText) {
  const ac = new AbortController();
  let idle = null;
  const bump = () => { clearTimeout(idle); idle = setTimeout(() => ac.abort(), TAROT_IDLE_MS); };
  let pendingDeal = null;
  let sawDone = false;
  const began = window.pageReportReply?.(TAROT_IDLE_MS - 1000);   // page-report.js
  bump();
  try {
    const r = await fetch('/api/tarot/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({messages, spread: filteredSpread(), session_id: spread?.session_id || null}),
      signal: ac.signal,
    });
    if (!r.ok) throw await chatRefusal(r);
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      bump();
      began?.();
      buf += dec.decode(value, {stream: true});
      const lines = buf.split('\n');
      buf = lines.pop();
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        let data;
        try { data = JSON.parse(line.slice(6)); } catch { continue; }
        if (data.type === 'text') { st.buffered += data.delta; if (onText) onText(st.buffered); }
        else if (data.type === 'error') throw new Error(data.detail || 'reader error');
        else if (data.type === 'done') sawDone = true;
        else if (data.type === 'tool_call') {
          const frame = handleToolCall(data, pendingSys);
          if (frame) pendingDeal = frame;
        }
      }
    }
  } catch (e) {
    if (ac.signal.aborted) throw new Error('no reply for 45s', {cause: e});
    throw e;
  } finally {
    clearTimeout(idle);
    began?.();
  }
  if (!sawDone) throw new Error('the connection dropped');
  return pendingDeal;
}

// One reader turn. Returns true when it finished; on failure the bubble is
// removed, nothing is saved, and the scrollback offers `retry`.
async function streamResponse(holdForGesture = null, retry = null) {
  clearTurnFailed();
  streaming = true;
  updateInputBarVisibility();
  const {div, body, cur} = addStreamDiv();
  const st = {buffered: '', displayed: '', serverDone: false, cancelled: false};
  const tw = createTypewriter(st, body, cur);
  const pendingSys = [];   // sys notes held until the reader finishes speaking
  let pendingDeal;         // frame to deal once the reader is done speaking

  // Voice mode holds the text until audio starts (reader "draws breath"); silent
  // mode types as text arrives. A held opening (holdForGesture, pre-generated on
  // load) holds ALL reveal until the first gesture, so the click adds no LLM wait.
  //
  // `isOn()` is half the question now, not just `ready()`: with the narrator
  // turned OFF there is no clock to pace to, so the reveal runs at the reader's
  // own pace from the first character instead of waiting for a voice that is
  // never coming.
  const willNarrate = tarotVoice.isOn() && tarotVoice.ready();
  let voiceCtl = null;
  if (!willNarrate && !holdForGesture) tw.guessed();
  // Voice on and nothing held: speak while the reply is still being written
  // (speech-series.js). A held turn (the opening, a resumed turn) keeps the
  // whole-reply path -- its text is all here before the gesture anyway.
  const ser = (willNarrate && !holdForGesture && tarotVoice.series) ? tarotVoice.series() : null;
  const cutter = ser ? speechCutter(ser) : null;
  let seriesDone = false;
  if (ser) tw.series(ser, () => { seriesDone = true; });

  let ok = true;
  try {
    pendingDeal = await readTurn(st, pendingSys, cutter ? (t => cutter.feed(t)) : null);
    if (cutter) {
      // The held last sentence goes now -- minus any flip invite on a deal turn.
      if (pendingDeal) st.buffered = stripDealInvite(st.buffered);
      cutter.end(st.buffered);
    }
    st.serverDone = true;
    // Held opening: generation is done; wait for the first gesture (unlocks
    // audio) before revealing/narrating — no LLM round-trip on the click.
    if (holdForGesture) await holdForGesture;
    const speakNow = ser ? false : holdForGesture ? (tarotVoice.isOn() && tarotVoice.ready()) : willNarrate;
    // Voice mode strips the trailing flip-invite BEFORE narrating so voice and
    // typewriter share the final text; silent mode strips after typing (below).
    if (speakNow && pendingDeal) st.buffered = stripDealInvite(st.buffered);
    if (speakNow) voiceCtl = tarotVoice.speak(st.buffered);
    // A live utterance paces the reveal across itself; a DEAD controller (voice
    // off, never unlocked, upstream gone) means type now, at the reader's pace.
    if (voiceCtl && voiceCtl.ok) tw.audio(voiceCtl);
    else if (!ser && (holdForGesture || speakNow)) tw.guessed();
    // wait for the reveal to catch up — and, in voice mode, for the voice to end
    while (
      st.displayed.length < st.buffered.length ||
      (ser && !seriesDone) ||
      (voiceCtl && voiceCtl.ok && !voiceCtl.ended)
    ) {
      await new Promise(res => setTimeout(res, 50));
    }
    cur.remove();
    // The deal turn ends at "let me set the cards." — the flip invite is the
    // frontend's job (drawSpread). Strip any the reader tacked on, so no dupe.
    if (pendingDeal) {
      const stripped = stripDealInvite(st.buffered);
      if (stripped !== st.buffered) {
        st.buffered = stripped;
        body.innerHTML = renderText(st.buffered);
      }
    }
    // backstop: reader named the Significator in prose but skipped the tool call.
    // Match the one court card it named and fill the slot so the flow continues.
    if (!significator && st.buffered) {
      const low = st.buffered.toLowerCase();
      const named = courtList().filter(c => low.includes(c.name.toLowerCase()));
      if (named.length === 1) {
        const c = named[0];
        significator = {card_id: c.card_id, name: c.name, image: c.image};
        localStorage.setItem(LS_SIG, JSON.stringify(significator));
        renderSigCard();
      }
    }
    for (const m of pendingSys) setStatus(m);   // held sys notes (latest wins)
    // voice was on but narration of ACTUAL prose failed — reader still read
    // silently. Surface it in the status bar (not reader prose). Skip when there
    // was nothing to narrate (a tool-only turn) — empty speech isn't a failure.
    if (st.buffered && voiceCtl && !voiceCtl.ok && voiceCtl.duration() === 0) {
      setStatus(`[ reader voice unavailable: ${voiceCtl.error || 'no audio'} ]`);
    }
    if (st.buffered && ser && !ser.ok && !ser.segs.some(sg => sg.chunks.length)) {
      setStatus(`[ reader voice unavailable: ${ser.error || 'no audio'} ]`);
    }
    if (st.buffered) {
      messages.push({role: 'assistant', content: st.buffered});
      persistReading();
    }
  } catch(e) {
    ok = false;
    st.serverDone = true;
    st.cancelled = true;
    if (ser) ser.abort('turn failed');
    // The whole turn is void: a half-typed reply would only be typed again by
    // the retry, under itself. Nothing was saved, so `messages` still ends on
    // the querent's side and the retry asks the same question.
    div.remove();
    showTurnFailed(e.message, retry);
    pendingDeal = null;
  }
  streaming = false;
  updateInputBarVisibility();
  // The turn is over. tarot-mic.js listens for this to re-arm a voice session;
  // the event says only "a reader turn finished" and knows nothing about the
  // microphone.
  terminal.dispatchEvent(new CustomEvent('tarot:reply-done'));
  // draw the spread only now — after the reader stopped and the note printed
  if (pendingDeal) drawSpread('three', pendingDeal);
  else focusInput();
  return ok;
}
