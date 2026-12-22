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

async function saveStartTime(cardId, startMin) {
  try { await _saveStartTime(cardId, startMin); } catch (e) { saveFailed(e); }
}
async function _saveStartTime(cardId, startMin) {
  const rd = await (await saveOk(await fetch('/api/rd'))).json();
  const allCards = rd.cards || [];
  const card = allCards.find(x => x.id === cardId);
  if (!card) return;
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
  // Merge-patch contract: send only the one mutated card, not the whole
  // fetched snapshot — the server shallow-merges by id, preserving every
  // other card's server-owned nudge state that this snapshot doesn't carry.
  saveOk(await fetch('/api/rd', {
    method: 'PATCH', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({cards: [card]}),
  }));
}

async function saveEstimatedTime(cardId, mins) {
  setStatus('saving...');
  try {
    const rd = await (await saveOk(await fetch('/api/rd'))).json();
    const allCards = rd.cards || [];
    const card = allCards.find(c => c.id === cardId);
    if (card) {
      card.estimated_time = mins;
      saveOk(await fetch('/api/rd', {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({cards: [card]}),
      }));
    }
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
  saveTimer = null;
  if (!pendingUpdates.length) return;
  const updates = [...pendingUpdates];
  pendingUpdates = [];
  setStatus('saving...');
  _hqSaving = true;
  try {
    saveOk(await fetch('/api/hq', {
      method: 'PATCH',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({updates}),
    }));
    setStatus('saved');
    setTimeout(() => setStatus(''), 1500);
  } catch(e) {
    saveFailed(e);
  } finally {
    _hqSaving = false;
  }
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
