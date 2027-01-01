// ── /hq saves: the queued day/order writes, the today-timeline writes, the toast ──
// Same global scope as hq-board.js (loaded before it); state lives in hq-core.js.
// A failed save must SAY so: #hq-status is hidden, so failures go to the
// toast. fetch() resolves on a 4xx/5xx, so a bad status is thrown here.
function saveOk(r) {
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r;
}
function saveFailed(e) {
  setStatus('save error: ' + e.message);
  showToast('save failed (' + e.message + ') - reload to see what stuck');
}

// Count a write while it runs, so a reload waits for it (hqCanReload).
async function whileSaving(write) {
  _hqSaving++;
  try { await write(); } catch (e) { saveFailed(e); } finally {
    _hqSaving--;
    reloadIfWanted();
  }
}

// One card as the server has it now (undefined when it is gone).
async function fetchCard(cardId) {
  const url = '/api/rd?id=' + encodeURIComponent(cardId);
  const rd = await saveOk(await fetch(url, {cache: 'no-store'})).json();
  return rd.cards.find(c => c.id === cardId);
}

// Change one card: `mutate` edits it as the server has it now, and only the fields
// that came out different are sent. The server merges by id, so a note or a nudge
// step written between the read and this write stays.
async function patchFields(cardId, mutate) {
  const card = await fetchCard(cardId);
  if (!card) return;
  const was = {};
  Object.keys(card).forEach(k => { was[k] = JSON.stringify(card[k]); });
  mutate(card);
  const sent = {id: cardId};
  Object.keys(card).forEach(k => { if (JSON.stringify(card[k]) !== was[k]) sent[k] = card[k]; });
  if (Object.keys(sent).length === 1) return;
  saveOk(await fetch('/api/rd', {
    method: 'PATCH', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({cards: [sent]}),
  }));
}

async function saveStartTime(cardId, startMin) {
  await whileSaving(() => patchFields(cardId, card => _moveStart(card, startMin)));
}
function _moveStart(card, startMin) {
  card.dir_start_min = startMin;
  // Dragging the block on the today timeline moves the event with it: keep the
  // event time = block start + prep, so the due TIME follows the drag while the
  // due DATE is untouched (between-column drags, which go through /api/hq, don't
  // touch the time at all). Only retime cards that already carry a clock time:
  // scheduled_time on a scheduled card (it has no due date, scheduler.adopt_due).
  const m = ((startMin + (card.prep_time || 0)) % 1440 + 1440) % 1440;
  const hhmm = `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
  if (card.scheduled_time) card.scheduled_time = hhmm;
  else if (card.due_date) card.due_date = card.due_date.split('T')[0] + 'T' + hhmm;
}

async function saveEstimatedTime(cardId, mins) {
  setStatus('saving...');
  try {
    await patchFields(cardId, card => { card.estimated_time = mins; });
    setStatus('saved');
    setTimeout(() => setStatus(''), 1200);
  } catch(e) { saveFailed(e); }
}

function queueUpdate(cardId, scheduledDay, order) {
  const idx = pendingUpdates.findIndex(u => u.id === cardId);
  const upd = {id: cardId};
  if (scheduledDay !== undefined) upd.scheduled_day = scheduledDay || null;
  if (order !== undefined) upd.order = order;
  if (idx >= 0) pendingUpdates[idx] = {...pendingUpdates[idx], ...upd};
  else pendingUpdates.push(upd);
  if (saveTimer) clearTimeout(saveTimer);
  saveTimer = setTimeout(flushUpdates, 600);
}

async function flushUpdates() {
  // Clear the timer handle FIRST: hqCanReload() reads it as "a save is
  // pending", and leaving the fired handle set wedged it truthy forever --
  // after the first drag of a session every live/wake reload was skipped and
  // the board went stale until a manual refresh. _hqSaving covers the window
  // the handle used to (wrongly) cover: the in-flight PATCH itself.
  clearTimeout(saveTimer);
  saveTimer = null;
  if (!pendingUpdates.length) return;
  const updates = [...pendingUpdates];
  pendingUpdates = [];
  setStatus('saving...');
  await whileSaving(async () => {
    saveOk(await fetch('/api/hq', {
      method: 'PATCH', keepalive: true,   // it outlives the page (below)
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({updates}),
    }));
    setStatus('saved');
    setTimeout(() => setStatus(''), 1500);
  });
}

// Leaving /hq right after a drop: the move still waits for its 600 ms, and a page
// that is gone or frozen never sends it.
function flushOnLeave() { if (saveTimer) flushUpdates(); }
window.addEventListener('pagehide', flushOnLeave);
document.addEventListener('visibilitychange', () => { if (document.hidden) flushOnLeave(); });

// A drop that takes a card off its day redraws the board from the server. The
// reload follows the save, however long that takes: timed beside it, a slow save
// lost the race and the card jumped back to its old day.
async function saveAndReload() {
  await flushUpdates();
  await load(weekStart);
}

function setStatus(msg) {
  document.getElementById('hq-status').textContent = msg;
}

let toastTimer = null;
function showToast(msg) {
  const el = document.getElementById('hq-toast');
  el.textContent = msg;
  el.classList.add('show');
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 4000);
}
