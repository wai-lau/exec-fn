
// focus the composer whenever it is the querent's turn. Retries across a few
// frames because focus on a just-unhidden element is silently dropped.
function _caretToEnd() {
  // contenteditable .focus() alone leaves no caret/selection inside the node, so
  // typing has nowhere to land. Put the caret at the end explicitly.
  const sel = window.getSelection();
  if (!sel) return;
  const range = document.createRange();
  range.selectNodeContents(_msgInput);
  range.collapse(false);
  sel.removeAllRanges();
  sel.addRange(range);
}

// The querent may type only when it is their turn: NOT while the reader streams
// a turn (reader-speaking) and NOT while the opening is held for the first
// gesture (opening-pending). Gating focus on this keeps the caret (and the soft
// keyboard) from appearing mid-reading -- the cursor shows only when it's time
// to type.
function _canType() {
  return !document.body.classList.contains('reader-speaking')
      && !document.body.classList.contains('opening-pending');
}

function focusInput() {
  if (document.body.classList.contains('no-input')) return;
  if (cardZoom.classList.contains('open')) return;
  if (!_canType()) return;
  // Not during a voice session: focusing the box is what raises the keyboard,
  // shrinks the viewport and takes the spread with it -- for an input nobody is
  // typing into. Same rule /cc follows (cc.js sendMsg).
  if (typeof tarotMicActive === 'function' && tarotMicActive()) return;
  const tries = [0, 60, 180];
  for (const t of tries) {
    setTimeout(() => {
      if (document.body.classList.contains('no-input')) return;
      if (cardZoom.classList.contains('open')) return;
      if (!_canType()) return;
      _msgInput.focus({preventScroll: true});
      // only seat the caret if focus actually landed and there isn't already a
      // live selection inside the field (don't stomp a mid-edit cursor)
      if (document.activeElement === _msgInput) {
        const sel = window.getSelection();
        if (!sel || !sel.rangeCount || !_msgInput.contains(sel.anchorNode)) _caretToEnd();
        renderCaret();
      }
    }, t);
  }
}

const _pre = document.getElementById('input-pre');
const _post = document.getElementById('input-post');
const _inputCursor = document.getElementById('input-cursor');
const _msgInput = document.getElementById('msg-input');

// The caret mirror is shared (chat-dom.js): four surfaces drew the same one,
// and the panel's copy had already drifted past the WebKit fix.
const _caret = chatCaret(_msgInput, _pre, _post);
const renderCaret = _caret.render;

_msgInput.addEventListener('input', renderCaret);

// keep the terminal bottom pinned to the top of the input bar so a multi-line
// input pushes the scrollback up instead of covering it
const _inputBar = document.getElementById('input-bar');
const _syncInputH = () => {
  document.documentElement.style.setProperty('--input-h', _inputBar.offsetHeight + 'px');
  terminal.scrollTop = terminal.scrollHeight;
};
new ResizeObserver(_syncInputH).observe(_inputBar);
_syncInputH();
_msgInput.addEventListener('blur', () => { _inputCursor.style.display = 'none'; });
_msgInput.addEventListener('focus', () => { _inputCursor.style.display = ''; renderCaret(); });
_msgInput.addEventListener('keyup', renderCaret);
_msgInput.addEventListener('click', renderCaret);
document.addEventListener('selectionchange', () => {
  if (document.activeElement === _msgInput) renderCaret();
});
_msgInput.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMsg(); }
});
// Paste plain text only: rich HTML drags in inline colors (invisible on the
// dark terminal) and stray nodes the input wasn't built for.
_msgInput.addEventListener('paste', e => {
  e.preventDefault();
  const text = (e.clipboardData || window.clipboardData).getData('text/plain');
  document.execCommand('insertText', false, text);
  renderCaret();
  _syncInputH();
});

// last-resort: if auto-focus was dropped, the first printable keystroke routes
// into the composer
document.addEventListener('keydown', e => {
  if (document.activeElement === _msgInput) return;
  if (document.body.classList.contains('no-input')) return;
  if (cardZoom.classList.contains('open')) return;
  if (!_canType()) return;
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key.length === 1) {
    _msgInput.focus({preventScroll: true});
    // place caret at end so the in-flight char appends correctly
    const sel = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(_msgInput);
    range.collapse(false);
    sel.removeAllRanges();
    sel.addRange(range);
  }
});

async function resetAll() {
  // Block Reset while a reader turn is in flight: streamResponse() (tarot-stream.js)
  // holds and writes the shared `significator`/`spread`/`messages` globals by name
  // for its whole lifetime (set_significator, deal_spread, the final assistant
  // push) and only flips `streaming` false once those writes are done — so gating
  // on it here means a stale in-flight turn can never resurrect state into a
  // reading that was just wiped. Checked again after the (awaited) save in case a
  // turn started while that fetch was in flight.
  if (streaming) {
    setStatus('[ reset blocked: reader still speaking — try again once this turn finishes ]');
    return;
  }
  if (!confirm('Reset everything? This reading will be saved, then Significator, spread, and chat history cleared.')) return;
  await saveReading(true);
  if (streaming) {
    setStatus('[ reset blocked: reader still speaking — try again once this turn finishes ]');
    return;
  }
  significator = null;
  spread = null;
  messages = [];
  localStorage.removeItem(LS_SIG);
  localStorage.removeItem(LS_SPREAD);
  localStorage.removeItem(LS_MESSAGES);
  readingId = newReadingId();
  terminal.innerHTML = '';
  renderSigCard();
  renderSpread();
  // A reset lands on a fresh first turn, so it takes a canned opening too — a
  // different one, since fetchClip re-picks at random.
  startOpeningTurn(`[opened /tarot; no Significator yet, no spread; ${tarotTimeMarker()}]`, true);
}

function tarotTimeMarker() {
  const d = new Date();
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  const h = d.getHours();
  let band;
  if (h < 5)       band = 'late-night';
  else if (h < 8)  band = 'predawn';
  else if (h < 11) band = 'morning';
  else if (h < 14) band = 'midday';
  else if (h < 17) band = 'afternoon';
  else if (h < 20) band = 'dusk';
  else if (h < 23) band = 'evening';
  else             band = 'late-night';
  return `time=${hh}:${mm} ${band}`;
}
document.getElementById('reset-btn').addEventListener('click', resetAll);

sigCard.addEventListener('click', () => {
  if (significator) openZoom(significator.image, significator.name, 'Significator');
});
cardZoom.addEventListener('click', closeZoom);
renderSigCard();

focusInput();

// iOS raises the soft keyboard only for a focus() that runs synchronously inside
// a user gesture — never from a setTimeout (so focusInput, which defers, can't do
// it). The send (return key) and zoom-dismiss taps already focus in-gesture; the
// one gap is the opening turn, which has no gesture. Seat focus on the first page
// interaction so the first question is typable, then later gestures keep it up.
function _focusNow() {
  if (document.body.classList.contains('no-input')) return;
  if (cardZoom.classList.contains('open')) return;
  if (!_canType()) return;
  if (typeof tarotMicActive === 'function' && tarotMicActive()) return;
  _msgInput.focus({preventScroll: true});
  if (document.activeElement === _msgInput) { _caretToEnd(); renderCaret(); }
}
(function armOpeningFocus() {
  const onFirst = e => {
    // Taps on a real control (the input, a button/link, a card, the zoom) manage
    // their own focus — let them through.
    // `#input-prompt` is the MIC and it is a <span>, so it matches none of the
    // control selectors -- without it here, preventDefault() below eats the
    // very first tap on it and the voice session takes two taps to start.
    if (e.target.closest('button, a, input, textarea, [contenteditable], #input-prompt, #spread-area, #card-zoom')) {
      document.removeEventListener('pointerdown', onFirst, true);
      return;
    }
    // Empty-space tap: without this, completing the tap on a non-editable element
    // blurs the input we just focused and iOS drops the keyboard. preventDefault
    // stops the tap from stealing focus.
    e.preventDefault();
    document.removeEventListener('pointerdown', onFirst, true);
    _focusNow();
  };
  document.addEventListener('pointerdown', onFirst, { capture: true, passive: false });
})();

// Tapping the reader's text area focuses the composer (raises the soft keyboard)
// so a reply can be typed without aiming at the input bar. Use `click`, not
// `pointerdown`: pointerdown on the non-focusable terminal moves focus away as
// the tap completes (blurring the input we just focused), whereas click fires
// after that and the focus sticks — and a scroll-drag yields no click, so the
// scrollback still drags. Skip while the reader speaks (don't cover the reading)
// and when a real control/card/zoom owns the tap.
terminal.addEventListener('click', e => {
  if (document.body.classList.contains('reader-speaking')) return;
  if (e.target.closest('button, a, input, textarea, [contenteditable], #card-zoom')) return;
  _focusNow();
});

// ALWAYS RESUME (owner rule, 2026-12-07: a reading resumes whenever it can; Reset
// is the visitor's way out). This used to wipe the history of a reading with
// no Significator yet -- so a reload mid-interview, which Safari does to a tab
// left in the background, threw away every answer and started over.
//
// Nothing in this browser (a new device, or Safari clearing storage after a
// week away): the owner's open reading comes back from the server. Guests get
// null, and so does a reading that ended with Reset.
async function restoreFromServer() {
  try {
    const r = await fetch('/api/tarot/resume', {signal: AbortSignal.timeout(3000)});
    const got = r.ok ? (await r.json()).reading : null;
    if (!got || !Array.isArray(got.messages) || !got.messages.length) return;
    significator = got.significator || null;
    spread = got.spread || null;
    messages = got.messages;
    readingId = got.id;
    localStorage.setItem(LS_ID, readingId);
    if (significator) localStorage.setItem(LS_SIG, JSON.stringify(significator));
    if (spread) localStorage.setItem(LS_SPREAD, JSON.stringify(spread));
    localStorage.setItem(LS_MESSAGES, JSON.stringify(messages));
  } catch { /* no server copy: a fresh reading */ }
}

function replayMessages() {
  for (const m of messages) {
    if (isHiddenLine(m)) {
      continue; // deal marker + frontend flip invite: kept for the model, never drawn
    } else if (m.role === 'user' && m.content.startsWith('[') && m.content.endsWith(']')) {
      addEventMsg(m.content);
    } else {
      addMsg(m.role, m.content);
    }
  }
}

// Faint terminal hint shown while the opening turn waits for the first gesture
// (voice on, not yet unlocked). Returns a cleanup that removes it.
function showBeginHint() {
  const hint = document.createElement('div');
  hint.className = 'begin-hint';
  hint.textContent = '[ tap anywhere to begin the reading ]';
  terminal.appendChild(hint);
  return () => hint.remove();
}

// The opening marker for a reading with no history yet. A FIRST turn (no
// Significator, no spread) is the one opening whose content is only a function
// of the hour, so it can come from the pre-generated set (tarot-opening.js);
// the other two answer a state the canned clips know nothing about.
function openingMarker() {
  const tm = tarotTimeMarker();
  if (!significator && spread) {
    return [`[opened /tarot; no Significator yet (spread already drawn — Significator must be chosen before any reading continues); ${tm}]`, false];
  }
  if (!significator) return [`[opened /tarot; no Significator yet, no spread; ${tm}]`, true];
  return [`[opened /tarot; Significator already chosen: ${significator.name}; no spread yet; ${tm}]`, false];
}

(async function initReading() {
  // Unlock on the first gesture from the very start: the server lookup below
  // is a wait before any opening arms its own unlock, and a tap that lands in
  // it must still count (the opening then sees audio already unlocked).
  tarotVoice.armPersistedUnlock();
  if (!messages.length && !significator && !spread) {
    await restoreFromServer();
    renderSigCard();
  }
  replayMessages();
  updateInputBarVisibility();
  loadSpreadsMeta().then(renderSpread);
  if (!messages.length) {
    const [ev, canned] = openingMarker();
    startOpeningTurn(ev, canned);
  } else if (messages[messages.length - 1].role === 'user') {
    resumePendingTurn();
  } else {
    // Returning mid-reading: the unlock armed above makes the next reader turn
    // narrate. Nothing is about to speak here, so if the reader's voice is down
    // the note can go up straight away.
    tarotVoice.probeHome().then(() => TarotOpening.noteIfVoiceDown());
  }
})();
