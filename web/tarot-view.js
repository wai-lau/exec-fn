const LS_SPREAD = 'tarot.spread';
const LS_MESSAGES = 'tarot.messages';
const LS_SIG = 'tarot.significator';
// One id per reading, kept until Reset: the owner's copy on the server is
// updated in place under it after every turn (api/tarot/routes.py save).
const LS_ID = 'tarot.reading_id';

const COURT_RANKS = ['page', 'knight', 'queen', 'king'];
const COURT_RANK_LABEL = {page: 'Page', knight: 'Knight', queen: 'Queen', king: 'King'};
const COURT_SUITS = ['cups', 'wands', 'swords', 'pentacles'];
const COURT_SUIT_LABEL = {cups: 'Cups', wands: 'Wands', swords: 'Swords', pentacles: 'Pentacles'};

function courtList() {
  const out = [];
  for (const rank of COURT_RANKS) {
    for (const suit of COURT_SUITS) {
      const id = `${rank}_of_${suit}`;
      const name = `${COURT_RANK_LABEL[rank]} of ${COURT_SUIT_LABEL[suit]}`;
      out.push({card_id: id, name, image: `/tarot/cards/${id}.jpg`});
    }
  }
  return out;
}

let spread = JSON.parse(localStorage.getItem(LS_SPREAD) || 'null');
let messages = JSON.parse(localStorage.getItem(LS_MESSAGES) || '[]');
let significator = JSON.parse(localStorage.getItem(LS_SIG) || 'null');
let spreadsMeta = null;
let streaming = false;
let readingId = localStorage.getItem(LS_ID) || newReadingId();

function newReadingId() {
  const id = 'r-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
  localStorage.setItem(LS_ID, id);
  return id;
}

// Save the reading after every turn: to localStorage (a reload, or Safari
// dropping the tab, resumes exactly here) and -- for the owner only, the server
// decides -- to tarot_readings.json, so a reading is kept even if it never
// reaches Reset. Server writes are debounced: a turn can persist twice.
let _saveTimer = null;
function persistReading() {
  localStorage.setItem(LS_MESSAGES, JSON.stringify(messages));
  clearTimeout(_saveTimer);
  _saveTimer = setTimeout(() => saveReading(false), 1000);
}

async function saveReading(closed) {
  clearTimeout(_saveTimer);
  if (!messages.length && !spread && !significator) return;
  try {
    await fetch('/api/tarot/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: readingId, closed: !!closed, significator, spread, messages }),
      keepalive: true,
    });
  } catch (e) {
    console.warn('reading save failed', e);
  }
}

const terminal = document.getElementById('terminal');
const spreadEmpty = document.getElementById('spread-empty');
const sigCard = document.getElementById('sig-card');
const phaseDebug = document.getElementById('phase-debug');
const eventDebug = document.getElementById('event-debug');
const cardZoom = document.getElementById('card-zoom');
const cardZoomImg = cardZoom.querySelector('img');
const cardZoomLabel = cardZoom.querySelector('.zoom-label');

const FRAME_LABELS = {
  past_present_future:       { past:'Past',      present:'Present',  future:'Future'  },
  situation_obstacle_advice: { past:'Situation', present:'Obstacle', future:'Advice'  },
};
function framePosLabel(positionKey) {
  const frame = (spread && spread.frame) || 'past_present_future';
  return FRAME_LABELS[frame]?.[positionKey];
}

// Remove a trailing flip-invite ("When you're ready, turn the **Past**.") that
// the reader appended to the deal turn against the prompt's ban — the frontend
// prints the canonical invite itself in drawSpread.
function stripDealInvite(t) {
  return t.replace(
    /\n+\s*(when you'?re ready[,.]?\s*)?(go ahead and\s+)?turn the\s+\*{0,2}[\w][\w ]*\*{0,2}\s*[.?!]*\s*$/i,
    ''
  ).trimEnd();
}

function currentPhase() {
  if (!significator) return ['1', 'baseline'];
  if (!spread) return ['2', 'query'];
  const flipped = spread.cards.filter(c => c.flipped).length;
  const total = spread.cards.length;
  if (flipped === 0) return ['3', 'encounter'];
  if (flipped < total) {
    const last = spread.cards.filter(c => c.flipped).slice(-1)[0];
    const label = framePosLabel(last.position) || last.position;
    return [`4 (${flipped}/${total})`, label.toLowerCase()];
  }
  return ['5', 'interlinked'];
}

function renderPhaseDebug() {
  const [num, label] = currentPhase();
  phaseDebug.textContent = `phase ${num} — ${label}`;
}

function sigLocked() {
  return !!(spread && spread.cards && spread.cards.some(c => c.flipped));
}

function renderSigCard() {
  sigCard.classList.toggle('set', !!significator);
  if (significator) {
    sigCard.innerHTML = `<img src="${significator.image}" alt="${significator.name}">`;
  } else {
    sigCard.innerHTML = '';
  }
  renderPhaseDebug();
}
const renderSigSlot = renderSigCard;

marked.use({ breaks: true });
// sanitised: marked passes raw HTML through (DOMPurify, web/vendor/)
function renderText(raw) { return DOMPurify.sanitize(marked.parse(raw)); }

function addMsg(role, text) {
  const div = document.createElement('div');
  div.className = 'msg ' + role;
  if (role === 'assistant' || role === 'user') {
    const body = document.createElement('div');
    body.className = 'msg-body';
    body.innerHTML = renderText(text);
    div.appendChild(body);
  } else {
    div.textContent = text;
  }
  terminal.appendChild(div);
  terminal.scrollTop = terminal.scrollHeight;
  return div;
}

// sys notes show in the top status bar (latest only), not the chat scrollback
function setStatus(text) {
  const el = document.getElementById('tarot-statusline');
  if (el) el.textContent = text || '';
}

// A turn that failed, said in the scrollback where the querent is looking (the
// status bar is hidden), with the one thing to do about it. Tapping it clears
// the line and runs `retry`; the next turn of any kind clears it too.
function showTurnFailed(reason, retry) {
  clearTurnFailed();
  const div = document.createElement('div');
  div.className = 'msg event turn-failed';
  div.textContent = `the reader lost the thread (${reason}) `;
  if (retry) {
    const b = document.createElement('button');
    b.className = 'turn-retry';
    b.textContent = '[ try again ]';
    b.addEventListener('click', () => { clearTurnFailed(); retry(); });
    div.appendChild(b);
  }
  terminal.appendChild(div);
  terminal.scrollTop = terminal.scrollHeight;
}

function clearTurnFailed() {
  for (const el of terminal.querySelectorAll('.turn-failed')) el.remove();
}

function addStreamDiv() {
  return chatStreamDiv(terminal, { className: 'reader-cursor' });
}

async function loadSpreadsMeta() {
  if (spreadsMeta) return spreadsMeta;
  const r = await fetch('/api/tarot/spreads');
  spreadsMeta = await r.json();
  return spreadsMeta;
}

const spreadGrid = document.getElementById('spread-grid');
const SPREAD_GRID_COLUMN = {past: 3, present: 4, future: 5};

function clearSpreadCards() {
  for (const el of spreadGrid.querySelectorAll('.tarot-card')) el.remove();
}

function nextPosition() {
  if (!spread || !spread.cards) return null;
  const next = spread.cards.find(c => !c.flipped);
  return next ? next.position : null;
}

function updateInputBarVisibility() {
  // input stays visible at all times — including while the reader speaks and
  // during the card-turning phase. The streaming send-guard still blocks
  // submits mid-stream.
  const wasHidden = document.body.classList.contains('no-input');
  document.body.classList.remove('no-input');
  // while the reader speaks, no card should beckon to be flipped
  document.body.classList.toggle('reader-speaking', streaming);
  if (wasHidden) {
    // input just reappeared: re-pin scroll to the last line and grab focus
    requestAnimationFrame(() => { terminal.scrollTop = terminal.scrollHeight; });
    focusInput();
  }
}

function renderSpread() {
  updateInputBarVisibility();
  clearSpreadCards();
  if (!spread || !spread.cards) {
    spreadEmpty.style.display = '';
    return;
  }
  spreadEmpty.style.display = 'none';
  const meta = spreadsMeta && spreadsMeta[spread.type];
  if (!meta) return;
  const posByKey = Object.fromEntries(meta.positions.map(p => [p.key, p]));
  const nextKey = nextPosition();
  for (const card of spread.cards) {
    const pos = posByKey[card.position];
    if (!pos) continue;
    const isNext = !card.flipped && card.position === nextKey;
    const isLocked = !card.flipped && !isNext;
    const el = document.createElement('div');
    el.className = 'tarot-card';
    el.dataset.position = card.position;
    el.dataset.cardId = card.card_id;
    el.dataset.flipped = card.flipped ? 'true' : 'false';
    el.dataset.reversed = card.reversed ? 'true' : 'false';
    el.dataset.next = isNext ? 'true' : 'false';
    el.dataset.locked = isLocked ? 'true' : 'false';
    el.style.gridColumn = SPREAD_GRID_COLUMN[card.position] || 'auto';
    const rot = (pos.rotate || 0) + ((card.flipped && card.reversed) ? 180 : 0);
    if (rot) el.style.transform = `rotate(${rot}deg)`;

    const back = document.createElement('img');
    back.className = 'back'; back.src = '/tarot/card_back.jpg?v=665aa432'; back.alt = '';
    el.appendChild(back);
    const face = document.createElement('img');
    face.className = 'face'; face.src = card.image; face.alt = card.name;
    el.appendChild(face);

    const label = document.createElement('div');
    label.className = 'card-label';
    const posLabel = framePosLabel(card.position) || pos.label;
    label.innerHTML = `<span>${posLabel}</span><span class="card-name">${card.name}${card.reversed ? ' (rev)' : ''}</span>`;
    el.appendChild(label);

    if (isNext || card.flipped) el.addEventListener('click', () => flipCard(card.position));
    spreadGrid.appendChild(el);
  }
  renderPhaseDebug();
}

async function flipCard(positionKey) {
  if (!spread) return;
  const card = spread.cards.find(c => c.position === positionKey);
  if (!card) return;
  // Revealed → zoom it. "Revealed" includes PAINTED (paintFlipped): during
  // the turn that commits a flip, card.flipped is still false, and the tap
  // used to fall through to the `streaming` guard and do nothing.
  const el = spreadGrid.querySelector(`.tarot-card[data-position="${positionKey}"]`);
  if (card.flipped || el?.dataset.flipped === 'true') {
    const meta = spreadsMeta && spreadsMeta[spread.type];
    const fallback = (meta && meta.positions.find(p => p.key === card.position)?.label) || card.position;
    const posLabel = framePosLabel(card.position) || fallback;
    openZoom(card.image, card.name + (card.reversed ? ' (reversed)' : ''), posLabel, card.reversed);
    return;
  }
  if (streaming) return;
  if (positionKey !== nextPosition()) return;
  const wasLocked = sigLocked();
  const meta = spreadsMeta && spreadsMeta[spread.type];
  const fallback = (meta && meta.positions.find(p => p.key === card.position)?.label) || card.position;
  const posLabel = framePosLabel(card.position) || fallback;
  const orient = card.reversed ? 'reversed' : 'upright';
  openZoom(card.image, card.name + (card.reversed ? ' (reversed)' : ''), posLabel, card.reversed);
  paintFlipped(card, meta && meta.positions.find(p => p.key === card.position));
  // Fire the reader turn immediately on flip — generate the response AND start the
  // voice/reveal as soon as the text is ready, WITHOUT waiting for the querent to
  // minimize. The card click is the audio-unlock gesture (document-capture
  // pointerdown unlock runs before this click handler), so TTS can begin the
  // moment the stream completes; the zoom stays up as a visual the querent
  // dismisses whenever (persistent closeZoom handler in tarot-chat.js).
  //
  // Don't commit `card.flipped`/persist/re-render until the turn actually
  // narrates the card: a network drop or backend error would otherwise leave
  // the position permanently revealed-but-uncommented (nextPosition() moves on,
  // no retry). On failure the card stays face-down-and-unlocked so tapping it
  // again retries the same turn.
  const ok = await autoTrigger(`[turned **${posLabel}**: ${card.name}, ${orient}]`,
                               null, () => flipCard(positionKey));
  if (ok) {
    card.flipped = true;
    localStorage.setItem(LS_SPREAD, JSON.stringify(spread));
    renderSpread();
    if (!wasLocked) renderSigCard();
  } else {
    renderSpread();   // the turn failed: take the optimistic face back off
  }
}

/* Paint one card face-up NOW, ahead of the turn that commits it.
 *
 * The COMMIT stays gated on the reader actually narrating (below) -- a dropped
 * request has to leave the position retryable. But the zoom is dismissed
 * whenever the querent likes, usually while the reading is still being read,
 * and behind it the card she had just turned was still showing its back: the
 * flip only reached the spread when the whole turn ended, voice and all. This
 * is the PAINT alone; `card.flipped` is still false, and a failed turn calls
 * renderSpread() which draws the back straight back over it. */
function paintFlipped(card, posMeta) {
  const el = spreadGrid.querySelector(`.tarot-card[data-position="${card.position}"]`);
  if (!el) return;
  el.dataset.flipped = 'true';
  el.dataset.next = 'false';
  const rot = (posMeta?.rotate || 0) + (card.reversed ? 180 : 0);
  if (rot) el.style.transform = `rotate(${rot}deg)`;
}

function openZoom(src, name, position, reversed) {
  cardZoomImg.src = src;
  cardZoomImg.alt = name;
  cardZoomImg.style.transform = reversed ? 'rotate(180deg)' : '';
  cardZoomLabel.innerHTML = `<strong>${name}</strong>${position ? `<br><span style="opacity:0.6">${position}</span>` : ''}`;
  cardZoom.classList.add('open');
  _msgInput.blur();
}

function closeZoom() {
  cardZoom.classList.remove('open');
  cardZoomImg.src = '';
  _msgInput.focus();
}

// Messages kept for the model but never drawn in the scrollback: the deal's
// `[drew a ... spread; N cards face-down]` state record and the flip invite
// the frontend writes alongside it (see drawSpread). Used by the reload replay
// so a refresh doesn't resurrect the two lines the live deal suppressed.
function isHiddenLine(m) {
  if (m.role === 'user') return m.content.startsWith('[drew a ');
  if (m.role === 'assistant')
    return /^when you'?re ready,\s*turn the\s+\*{0,2}[\w ]+\*{0,2}\.?$/i.test(m.content.trim());
  return false;
}

function addEventMsg(text) {
  if (text.startsWith('[opened /tarot')) {
    eventDebug.textContent = text;
    return;
  }
  const div = document.createElement('div');
  div.className = 'msg event';
  div.textContent = text;
  terminal.appendChild(div);
  terminal.scrollTop = terminal.scrollHeight;
  return div;
}

// Returns whether the turn actually produced reader content — streamResponse
// (tarot-stream.js) swallows its own errors (status-bar note, no throw), so the
// only externally-visible success signal is whether it pushed an assistant
// reply onto the shared `messages` array; on failure it pushes nothing beyond
// our own event marker. Callers that condition on outcome (flipCard) use this.
//
// A failed turn takes its event marker back off `messages` (and its line off
// the scrollback), so a retry -- `retry`, or by default the same marker again --
// sends it once, not twice.
async function autoTrigger(text, holdForGesture = null, retry = null) {
  if (streaming) return false;
  const line = addEventMsg(text);
  messages.push({role: 'user', content: text});
  const before = messages.length;
  await streamResponse(holdForGesture, retry || (() => autoTrigger(text)));
  const ok = messages.length > before;
  if (!ok && messages[messages.length - 1]?.content === text) {
    messages.pop();
    if (line) line.remove();
  }
  return ok;
}

async function drawSpread(type, frame = 'past_present_future') {
  if (spread) return;
  let drawn;
  try {
    const body = {spread_type: type};
    if (significator) body.significator_id = significator.card_id;
    const r = await fetch('/api/tarot/draw', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error(await r.text());
    drawn = await r.json();
  } catch (e) {
    alert('Draw failed: ' + e.message);
    return;
  }
  for (const c of drawn.cards) c.flipped = false;
  spread = drawn;
  spread.frame = frame;
  localStorage.setItem(LS_SPREAD, JSON.stringify(spread));
  await loadSpreadsMeta();
  renderSpread();
  renderSigSlot();
  const meta = spreadsMeta[spread.type];
  // Phase 3 is deterministic: record the deal marker and the first-position
  // flip invite ourselves. No model turn — the reader kept duplicating the
  // invite against the prompt's hard ban, so the frontend owns it.
  //
  // Both are pushed to `messages` (the model needs the deal state + its own
  // invite for continuity) but NEITHER is rendered: the deal turn already ends
  // on "let me set the cards" and the cards are sitting there face-down, so
  // echoing a bracketed state record and a second "turn the X" only repeats
  // what the spread already says. `isHiddenLine` keeps them out of the
  // reload replay too.
  const drewMarker = `[drew a ${meta?.label || spread.type} spread; ${spread.cards.length} cards face-down]`;
  messages.push({role: 'user', content: drewMarker});
  const firstPos = spread.cards[0]?.position;
  const label = framePosLabel(firstPos) || firstPos;
  const invite = `When you're ready, turn the **${label}**.`;
  messages.push({role: 'assistant', content: invite});
  persistReading();
  focusInput();
}


function filteredSpread() {
  const sig = significator ? {card_id: significator.card_id, name: significator.name} : null;
  if (!spread) return {type: null, revealed: [], face_down_positions: [], significator: sig};
  const revealed = spread.cards
    .filter(c => c.flipped)
    .map(c => ({position: c.position, card_id: c.card_id, name: c.name, reversed: c.reversed}));
  const face_down_positions = spread.cards.filter(c => !c.flipped).map(c => c.position);
  return {type: spread.type, revealed, face_down_positions, significator: sig};
}

async function sendMsg() {
  if (streaming) return;
  const input = document.getElementById('msg-input');
  const text = input.innerText.trim();
  if (!text) return;
  input.textContent = '';
  renderCaret();
  // Keep the keyboard up between typed messages -- but NOT during a voice
  // session, where focusing the box raises a keyboard over the spread for an
  // input nobody is typing into.
  if (typeof tarotMicActive !== 'function' || !tarotMicActive()) input.focus();
  addMsg('user', text);
  messages.push({role: 'user', content: text});
  // Saved BEFORE the reply: a reload mid-turn resumes by asking again.
  persistReading();
  await answerPending();
}

// Run the reader's turn for a querent message already on `messages` (typed
// just now, or left unanswered by a reload or a failed turn). Retrying is the
// same call, so it never re-sends the message, only asks again.
async function answerPending(holdForGesture = null) {
  if (streaming || messages[messages.length - 1]?.role !== 'user') return false;
  return streamResponse(holdForGesture, () => answerPending());
}

