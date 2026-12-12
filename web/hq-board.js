// Re-render every card element in place (no refetch) from current card state,
// then re-pack lanes. Called after a today drag/resize/done so positions reflow.
function redrawCards(track) {
  track.querySelectorAll('.dir-block, .dir-group').forEach(e => e.remove());
  scheduleCards.forEach(c => track.appendChild(hasBreakdown(c) ? createGroup(c, track) : createBlock(c, track)));
  computeColumns(scheduleCards);
  applyColumnLayout(scheduleCards, track);
}

let _tlResizeObs = null;   // rescales the timeline when the column height settles/changes
let _tlWrapH = 0;          // last wrap height TL_PX was computed from

function buildSchedule(cards) {
  const wrap = document.getElementById('hq-tl-wrap');
  if (!wrap) return;
  // zoom: scale px-per-minute so the view window (TL_VIEW_MIN) exactly fills the
  // column height. The full day (TL_H) overflows the wrap and stays scrollable.
  // wrap height is content-independent (flex:1 in a fixed full-height board), so
  // it's a stable basis once layout settles — the ResizeObserver below corrects
  // an early/zero first measurement and tracks viewport resizes.
  _tlWrapH = wrap.clientHeight;
  TL_PX = (_tlWrapH || TL_VIEW_MIN) / TL_VIEW_MIN;
  if (_nowInterval) { clearInterval(_nowInterval); _nowInterval = null; }

  scheduleCards = cards;
  cards.forEach(c => { c._startMin = c.dir_start_min != null ? c.dir_start_min : TL_START; });

  const tlWrap = document.createElement('div');
  tlWrap.style.cssText = 'display:flex;';

  const labels = document.createElement('div');
  labels.className = 'dir-tl-labels';
  labels.style.height = (TL_H * TL_PX) + 'px';

  const track = document.createElement('div');
  track.className = 'dir-tl-track';
  track.style.height = (TL_H * TL_PX) + 'px';

  const nowMin = nowMinutes();

  for (let h = 5; h <= 28; h++) {
    const y = (h * 60 - TL_START) * TL_PX;
    const hline = document.createElement('div');
    hline.className = 'tl-hour-line';
    hline.style.top = y + 'px';
    track.appendChild(hline);
    if (h < 28) {
      const lbl = document.createElement('div');
      lbl.className = 'dir-tl-label';
      lbl.style.top = y + 'px';
      lbl.textContent = String(h % 24).padStart(2, '0');
      labels.appendChild(lbl);
      const hline2 = document.createElement('div');
      hline2.className = 'tl-half-line';
      hline2.style.top = (y + 30 * TL_PX) + 'px';
      track.appendChild(hline2);
    }
  }

  [
    {label: 'lunch', start: 12*60, end: 13*60},
    {label: 'dinner', start: 18*60+30, end: 20*60},
  ].forEach(({label, start, end}) => {
    const el = document.createElement('div');
    el.className = 'tl-meal';
    el.style.top = ((start - TL_START) * TL_PX + 3) + 'px';
    el.style.height = ((end - start) * TL_PX - 6) + 'px';
    el.innerHTML = `<span class="tl-meal-label">[ ${label} ]</span>`;
    track.appendChild(el);
  });

  if (!cards.length) {
    const empty = document.createElement('div');
    empty.className = 'tl-empty';
    empty.textContent = 'nothing scheduled today';
    track.appendChild(empty);
  }
  cards.forEach(c => track.appendChild(hasBreakdown(c) ? createGroup(c, track) : createBlock(c, track)));
  computeColumns(cards);
  applyColumnLayout(cards, track);
  currentTrack = track;

  setupNowIndicator(wrap);

  tlWrap.appendChild(track);
  tlWrap.appendChild(labels);   // labels on the RIGHT of the track (right of the hour lines)
  wrap.innerHTML = '';
  wrap.appendChild(tlWrap);

  // drop target: drag a card from another day onto today's timeline (bind once;
  // Sortable watches the container, so rebuilds must not stack new instances)
  if (!wrap._sortableInit) {
    wrap._sortableInit = true;
    Sortable.create(wrap, {
      group: { name: 'hq', put: true, pull: false },
      draggable: '.__nodrag__',
      onAdd(evt) {
        const cardId = evt.item.dataset.id;
        evt.item.remove();
        queueUpdate(cardId, isoToday(), false);
        setTimeout(() => load(weekStart), 700);
      },
    });
  }

  // autoscroll so the current hour sits at the top of the view window
  if (nowMin >= TL_START && nowMin <= TL_END) {
    const hourTop = Math.floor(nowMin / 60) * 60;
    wrap.scrollTop = Math.max(0, (hourTop - TL_START) * TL_PX - 6);
  }

  // rescale when the real column height is known (first layout / font settle) or
  // the viewport resizes. Observe the wrap (content-independent height) so this
  // fires only on genuine size changes, not on our own track rebuilds.
  if (!_tlResizeObs) {
    _tlResizeObs = new ResizeObserver(() => {
      const h = wrap.clientHeight;
      if (h && Math.abs(h - _tlWrapH) > 1) buildSchedule(scheduleCards);
    });
    _tlResizeObs.observe(wrap);
  }
}

// Current-time indicator + past "hider" overlay. Cover + now-line live on the
// column (not the scrolling track) so they bleed to the screen top/side, under
// the date. The clock sits in today's header, never over a card (it used to ride
// the now-line and covered the very card in progress). Sets the module-level timer.
function setupNowIndicator(wrap) {
  const col = wrap.parentElement;
  col.querySelectorAll('.tl-past, .tl-now-line').forEach(e => e.remove());
  const pastOverlay = document.createElement('div');
  pastOverlay.className = 'tl-past';
  pastOverlay.style.display = 'none';
  col.appendChild(pastOverlay);
  const nowLine = document.createElement('div');
  nowLine.className = 'tl-now-line';
  nowLine.style.display = 'none';
  col.appendChild(nowLine);
  const nowClock = document.getElementById('hq-now-clock');

  // the track scrolls inside the wrap; project the now-minute into the column's
  // coordinate space so the cover/line follow the scroll while spanning the
  // full column width (and the cover reaches the screen top, under the date).
  function positionNow() {
    const m = nowMinutes();
    if (m < TL_START || m > TL_END) {
      nowLine.style.display = 'none';
      pastOverlay.style.display = 'none';
      return;
    }
    const headerH = wrap.offsetTop;               // header sits above the wrap
    const viewBot = headerH + wrap.clientHeight;  // timeline viewport bottom
    const nowY = (m - TL_START) * TL_PX;
    const screenY = headerH + nowY - wrap.scrollTop;
    // now-line: only while within the timeline viewport
    const lineVis = screenY >= headerH && screenY <= viewBot;
    nowLine.style.display = lineVis ? '' : 'none';
    nowLine.style.top = screenY + 'px';
    // cover: screen top down to the now-line; full viewport when now is below
    // the fold, hidden when the whole viewport is still in the future
    let coverH = 0;
    if (screenY >= viewBot) coverH = viewBot;
    else if (screenY > headerH) coverH = screenY;
    pastOverlay.style.display = coverH > 0 ? '' : 'none';
    pastOverlay.style.height = coverH + 'px';
  }
  // Once a second, never per frame: the CRT stack's backdrop-filter panes re-read
  // the whole viewport on every frame something under them changes, and the old
  // rAF centisecond clock changed every frame, forever. Scrolling the timeline
  // re-places the line/cover itself (onscroll, so rebuilds never stack listeners).
  function tick() {
    const n = new Date();
    if (nowClock) nowClock.textContent = `${String(n.getHours()).padStart(2, '0')}:${String(n.getMinutes()).padStart(2, '0')}`;
    positionNow();
  }
  tick();
  _nowInterval = setInterval(tick, 1000);
  wrap.onscroll = positionNow;
}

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
  saveOk(await fetch('/api/rd', {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({cards: [card]})}));
}

async function saveEstimatedTime(cardId, mins) {
  setStatus('saving...');
  try {
    const rd = await (await saveOk(await fetch('/api/rd'))).json();
    const allCards = rd.cards || [];
    const card = allCards.find(c => c.id === cardId);
    if (card) {
      card.estimated_time = mins;
      saveOk(await fetch('/api/rd', {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({cards: [card]})}));
    }
    setStatus('saved');
    setTimeout(() => setStatus(''), 1200);
  } catch(e) { saveFailed(e); }
}

function dayCellHtml(day, today) {
  const isToday = day === today;
  const dow = new Date(day + 'T12:00:00').getDay();
  const isWeekend = dow === 0 || dow === 6;
  const dayLabel = fmtDay(day).split(',')[0];
  const [month, dayNum] = fmtDay(day).replace(/^[^,]+, /, '').split(' ');
  // month and day number as separate spans: a tight row label hides them
  // one at a time (hq-row-label.js)
  const dateHtml = `<span class="hq-date"><span class="hq-month">${month}</span> `
    + `<span class="hq-daynum">${dayNum}</span></span>`;
  const hdr = `<div class="hq-col-hdr${isToday?' today-hdr':''}">
      <div class="hq-day-name">${dayLabel} ${dateHtml}${isToday
        ? ' <span class="hq-now-clock" id="hq-now-clock"></span>' : ''}</div>
    </div>`;
  // today renders as a timeline instead of a card list
  if (isToday) {
    return `<div class="hq-col today-col${isWeekend?' weekend':''}" data-day="${day}">${hdr}${remLinesHtml(day)}
      <div class="hq-tl-wrap" id="hq-tl-wrap"><span style="opacity:0.3;padding:12px;font-size:0.75rem">loading…</span></div>
    </div>`;
  }
  const cards = (weekData.days[day] || []).filter(c => !c.is_reminder);
  return `<div class="hq-col${isWeekend?' weekend':''}" data-day="${day}">${hdr}${remLinesHtml(day)}
    <div class="hq-list" id="hq-list-${day}">${cards.map(c=>renderCard(c,day)).join('')}</div>
  </div>`;
}

// A non-today day as a full-width ROW: a vertical-text day label spine on the
// left, cards flowing horizontally to its right. data-day + #hq-list-<day> are
// preserved so drag targeting (elementFromPoint) and Sortable are unchanged.
function dayRowHtml(day, today) {
  const dow = new Date(day + 'T12:00:00').getDay();
  const isWeekend = dow === 0 || dow === 6;
  const dayLabel = fmtDay(day).split(',')[0];
  const [month, dayNum] = fmtDay(day).replace(/^[^,]+, /, '').split(' ');
  // month and day number as separate spans: a tight row label hides them
  // one at a time (hq-row-label.js)
  const dateHtml = `<span class="hq-date"><span class="hq-month">${month}</span> `
    + `<span class="hq-daynum">${dayNum}</span></span>`;
  const cards = (weekData.days[day] || []).filter(c => !c.is_reminder);
  return `<div class="hq-col hq-row${isWeekend?' weekend':''}" data-day="${day}">
    <div class="hq-row-label"><span class="hq-day-name">${dayLabel}</span> ${dateHtml}</div>
    <div class="hq-row-body">${remLinesHtml(day)}
      <div class="hq-list hq-list-row" id="hq-list-${day}">${cards.map(c=>renderCard(c,day)).join('')}</div>
    </div>
  </div>`;
}

// Reminders are a note that a day exists, not work: one thin line each at the
// top of their day, styled like the R&D reminders bar (chipStyle), never a card.
function remLinesHtml(day) {
  const rems = (weekData.days[day] || []).filter(c => c.is_reminder);
  if (!rems.length) return '';
  return `<div class="hq-rems">${rems.map(c => {
    const {color, bg, border} = chipStyle(c);
    // outlined like an idea card: the category's card border, else the chip's
    const cat = _catKey(c);
    const line = cat ? `var(--card-${cat}-border)` : border;
    return `<div class="hq-rem" data-id="${c.id}" style="color:${color};background:${bg};border-color:${line}">${hqEsc(c.title)}</div>`;
  }).join('')}</div>`;
}

function buildBoard() {
  if (!weekData) return;
  const today = isoToday();

  // Always include today even when viewing a different week
  if (!weekData.days[today]) weekData.days[today] = [];
  const days = Object.keys(weekData.days).sort();

  // today (timeline) = tall column on the left; the other 6 days = full-width
  // rows stacked to its right, each row's cards flowing horizontally. Pin today
  // to the timeline explicitly (not days[0]) so it holds if the week view shifts.
  const rest = days.filter(d => d !== today).slice(0, 6);
  let html = `<div class="hq-colgroup today-group">${dayCellHtml(today, today)}</div>`;
  html += `<div class="hq-rows">${rest.map(day => dayRowHtml(day, today)).join('')}</div>`;

  document.getElementById('hq-board').innerHTML = html;
  initSortable(days);
  document.querySelectorAll('.hq-card').forEach(el => {
    el.addEventListener('click', () => { if (!_hqDragging) openCardDialog(el.dataset.id, () => load(weekStart), 'hq'); });
  });
  document.querySelectorAll('.hq-rem').forEach(el => {
    el.addEventListener('click', () => openCardDialog(el.dataset.id, () => load(weekStart), 'hq'));
  });
  // build the today timeline (drop target + blocks)
  const todayCards = (weekData.days[today] || []).filter(c => !c.is_reminder && !c.is_book);
  buildSchedule(todayCards);
  hideCutNotes();
  fitRowLabels();  // hq-row-label.js
}

function initSortable(days) {
  const unscheduleEl = document.getElementById('hq-unschedule');

  Sortable.create(unscheduleEl, {
    group: { name: 'hq', put: true, pull: false },
    animation: 120,
    ghostClass: 'sortable-ghost',
    onAdd(evt) {
      const cardId = evt.item.dataset.id;
      evt.item.remove();
      queueUpdate(cardId, null, false);
      setTimeout(() => load(weekStart), 700);
    },
  });

  days.forEach(day => {
    const el = document.getElementById('hq-list-' + day);
    if (!el) return;
    Sortable.create(el, {
      group: 'hq',
      animation: 120,
      ghostClass: 'sortable-ghost',
      delay: 300,
      delayOnTouchOnly: true,
      onStart() {
        _hqDragging = true;
        document.body.classList.add('hq-dragging');
      },
      onEnd(evt) {
        _hqDragging = false;
        document.body.classList.remove('hq-dragging');
        const cardId = evt.item.dataset.id;
        const cardDue = evt.item.dataset.due;
        const toDay = evt.to.id.replace('hq-list-', '');

        if (evt.to === unscheduleEl) return;

        if (cardDue && toDay > cardDue) {
          showToast(`Warning: scheduling after due date (${cardDue})`);
        }
        evt.to.querySelectorAll('.hq-card').forEach((el, i) => {
          if (el.dataset.id === cardId) queueUpdate(el.dataset.id, toDay, i);
          else queueUpdate(el.dataset.id, undefined, i);
        });
        if (evt.from !== evt.to) {
          evt.from.querySelectorAll('.hq-card').forEach((el, i) => {
            queueUpdate(el.dataset.id, undefined, i);
          });
        }
      },
    });
  });

  unscheduleEl.addEventListener('dragover', () => unscheduleEl.classList.add('drag-over'));
  unscheduleEl.addEventListener('dragleave', () => unscheduleEl.classList.remove('drag-over'));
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

function consult_oracle() {
  const unsched = weekData.unscheduled || [];
  if (!unsched.length) return;

  const today = isoToday();
  // Stay within backend window (today..today+6); skip today itself.
  const targetDays = Array.from({length: 6}, (_, i) => addDays(today, i + 1));

  // count already-scheduled cards per target day
  const counts = {};
  for (const day of targetDays) {
    counts[day] = (weekData.days[day] || []).length;
  }

  const stranded = [];
  for (const card of unsched) {
    // A No-Rollover card whose day has passed keeps that day: re-placing it is
    // the rollover the flag forbids, and archiving it afterwards recorded the
    // new day. The 4:30 run archives it (morning._archive_passed_no_rollover).
    if (card.no_rollover && card.scheduled_day && card.scheduled_day < today) {
      stranded.push(card);
      continue;
    }
    const day = targetDays.reduce((a, b) => counts[a] <= counts[b] ? a : b);
    counts[day]++;
    // Place locally so buildBoard renders it this paint — never leave a
    // card stranded in the (unrendered) unscheduled bucket.
    card.scheduled_day = day;
    (weekData.days[day] = weekData.days[day] || []).push(card);
    queueUpdate(card.id, day, false);
  }
  weekData.unscheduled = stranded;
}

async function load(start) {
  document.getElementById('hq-board').innerHTML = '<span class="hq-loading">loading...</span>';
  const url = start ? `/api/hq?start=${start}` : '/api/hq';
  // no-store: the JSON carries no cache headers and iOS Safari will happily
  // hand a suspended-then-woken tab its own stale copy of the board.
  const r = await fetch(url, {cache: 'no-store'});
  weekData = await r.json();
  weekStart = weekData.week_start;
  if (!start) consult_oracle();
  buildBoard();
}

// Skip a live reload mid-drag or while a layout save is pending (a refetch
// would clobber the in-flight edit); the next wake/event catches up.
function hqCanReload() { return !_hqDragging && !saveTimer && !_hqSaving; }

// exec bubble OR a serverside mutation (nudge/morning/discord, relayed as
// exec:cards-changed by exec-bubble.js on the monitor SSE cards_changed) ->
// reload live, preserving the current week view.
window.addEventListener('exec:cards-changed', () => { if (hqCanReload()) load(weekStart); });

// Wake/return catch-up: a page left open across the 4:30 rollover (or any
// serverside change while backgrounded/asleep) shows stale data — the SSE push
// isn't replayed after the tab was suspended. On returning to the foreground
// after a real gap, re-anchor to the fresh logical-today (load(null)) so a date
// rollover moves the "today" column. Mirrors graph-overlay's wake-reload.
let _hqHiddenAt = 0;
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') { _hqHiddenAt = Date.now(); return; }
  if (_hqHiddenAt && Date.now() - _hqHiddenAt > 30000 && hqCanReload()) load(null);
  _hqHiddenAt = 0;
});
window.addEventListener('pageshow', e => { if (e.persisted && hqCanReload()) load(null); });

load(null);
