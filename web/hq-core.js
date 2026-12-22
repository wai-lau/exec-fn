/* global cardStyle, notePreview */
const RECUR_LABEL = {week:'↺wk', 'bi-week':'↺2wk', month:'↺mo', holiday:'↺yr', birthday:'↺bday'};

let weekStart = null;
let weekData = null;
let pendingUpdates = [];
let saveTimer = null;
let _hqSaving = 0;       // writes in flight (saveTimer is already null by then)
let _hqDragging = false;

// today-column timeline state
let TL_PX = 1;                   // px per minute; rescaled per build to zoom the view window to fill the column
const TL_START = 4 * 60 + 30;    // 4:30am
const TL_END   = 28 * 60 + 30;   // 4:30am next day
const TL_H     = TL_END - TL_START; // 1440 (minutes; px = TL_H * TL_PX)
const TL_VIEW_MIN = 16 * 60;     // visible window: current hour + next 15; rest scrolls
const SNAP     = 15;
let currentTrack = null;
let scheduleCards = [];
let _nowInterval = null;
function snapMin(v) { return Math.round(v / SNAP) * SNAP; }
function nowMinutes() {
  const n = new Date();
  const m = n.getHours() * 60 + n.getMinutes();
  return m < TL_START ? m + 24 * 60 : m;
}
function durLabel(min) {
  return min >= 60 ? `${Math.floor(min/60)}h${min%60?min%60+'m':''}` : `${min}m`;
}

function isoToday() {
  const d = new Date();
  if (d.getHours() * 60 + d.getMinutes() < 4*60+30) d.setDate(d.getDate() - 1);
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
}

function addDays(iso, n) {
  const d = new Date(iso + 'T12:00:00');
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
}

function fmtDay(iso) {
  const d = new Date(iso + 'T12:00:00');
  return d.toLocaleDateString('en-US', {weekday:'short', month:'short', day:'numeric'});
}

function isOverdue(card, dayIso) {
  if (!card.due_date) return false;
  return dayIso > card.due_date.slice(0, 10);
}

// Day cards are not sized by duration — they grow to fit their content
// (title, meta, notes) so all the info is visible.
// Escape card text before it goes into markup: a gcal import puts OTHER people's
// invite titles (and an http:// .ics feed's) onto this owner-only page.
function hqEsc(s) {
  return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

// The secondary text (times, repeat mark, notes): the pair /rd uses (rd.js tc).
// This is the ONLY dimmer on it -- an opacity stacked on top left the time of an
// appointment at 1.7 to 1 on a bright card.
function hqMetaColor(bg, dark) {
  if (!bg) return 'hsl(var(--green-hsl) / 0.45)';
  return dark ? 'rgba(255,255,255,0.6)' : 'rgba(0,0,0,0.8)';
}

function renderCard(c, dayIso) {
  const {bg, border, dark} = cardStyle(c);
  const titleC = bg ? (dark ? 'inherit' : 'rgba(0,0,0,0.85)') : 'hsl(var(--green-hsl) / 0.8)';
  const metaC  = hqMetaColor(bg, dark);

  const over = (dayIso && isOverdue(c, dayIso)) ? '<span class="hq-overdue" title="overdue">!</span>' : '';
  const recur = c.recur_type ? `<span>${RECUR_LABEL[c.recur_type]||'↺'}</span>` : '';
  const late = !!(dayIso && isOverdue(c, dayIso));
  // on its own day the date is the row's label already: show the time alone
  // a scheduled card carries its clock as scheduled_time (no due date)
  const dueTxt = c.scheduled_time ? c.scheduled_time
    : !c.due_date ? '' : (dayIso && c.due_date.startsWith(dayIso)) ? c.due_date.slice(11) : c.due_date.slice(5).replace('T',' ');
  // overdue: the .overdue chip (hq.css) carries its own colour, readable on any fill
  const due = dueTxt ? `<span class="hq-due${late ? ' overdue' : ''}"${late ? '' : ` style="color:${metaC}"`}>${dueTxt}</span>` : '';
  const metaHtml = (recur || due) ? `<div class="hq-card-meta" style="color:${metaC}">${recur}${due}</div>` : '';
  const preview = notePreview(c);
  const notesHtml = preview
    ? `<div class="hq-card-notes" style="color:${metaC}">${hqEsc(preview)}</div>` : '';
  return `<div class="hq-card${bg ? '' : ' plain'}" data-id="${c.id}" data-due="${c.due_date||''}" style="${bg}${border}">
    ${over}
    <div class="hq-card-title" style="color:${titleC}">${hqEsc(c.title)}</div>
    ${metaHtml}
    ${notesHtml}
  </div>`;
}

// drop-target hit-testing for dragging a timeline block out to another day
function dropTarget(x, y) {
  if (x == null || y == null) return null;
  const el = document.elementFromPoint(x, y);
  if (!el) return null;
  if (el.closest('#hq-unschedule')) return 'unschedule';
  const col = el.closest('[data-day]');
  return col ? col.dataset.day : null;
}

function createBlock(c, track) {
  const {bg, border, dark} = cardStyle(c);
  const durMin = Math.max(SNAP, snapMin(c.estimated_time || 90));
  c._durMin = durMin;
  const topPx = Math.max(0, (c._startMin - TL_START) * TL_PX);
  const heightPx = Math.max(15, durMin * TL_PX);
  const titleC = bg ? (dark ? 'inherit' : 'rgba(0,0,0,0.85)') : 'hsl(var(--green-hsl) / 0.8)';
  const metaC  = hqMetaColor(bg, dark);

  const block = document.createElement('div');
  block.className = 'dir-block' + (bg ? '' : ' plain');
  block.dataset.id = c.id;
  block.style.cssText = `${bg}${border}top:${topPx + 3}px;height:${Math.max(13, heightPx - 6)}px;`;

  const titleEl = document.createElement('div');
  titleEl.className = 'dir-block-title';
  titleEl.style.color = titleC;
  titleEl.textContent = c.title;

  const metaEl = document.createElement('div');
  metaEl.className = 'dir-block-meta';
  metaEl.style.color = metaC;
  metaEl.innerHTML = `<span class="dur-lbl" style="display:none">${durLabel(durMin)}</span>`;

  const resizeHandle = document.createElement('div');
  resizeHandle.className = 'dir-resize';

  if (durMin <= 30) {
    block.style.justifyContent = 'center';
    titleEl.style.marginBottom = '0';
    block.append(titleEl, resizeHandle);
  } else if (notePreview(c) && heightPx >= 44) {
    const notesEl = document.createElement('div');
    notesEl.className = 'dir-block-notes';
    notesEl.style.color = metaC;
    notesEl.textContent = notePreview(c);
    block.append(titleEl, metaEl, notesEl, resizeHandle);
  } else {
    block.append(titleEl, metaEl, resizeHandle);
  }

  // Drag uses the shared startTimelineDrag (the same floating-ghost drag the
  // group spines use; defined in hq-groups.js) with block-specific opts.
  // Resize is local (startResize). State rides one `ds` object inside the drag.
  block.addEventListener('mousedown', e => {
    if (resizeHandle.contains(e.target)) return;
    e.preventDefault();
    startTimelineDrag(c, track, blockDragOpts(c, block), e.clientX, e.clientY, ev => ev.clientX, ev => ev.clientY);
  });
  block.addEventListener('touchstart', e => {
    if (resizeHandle.contains(e.target)) return;
    const t0Y = e.touches[0].clientY, t0X = e.touches[0].clientX;
    let timer = setTimeout(() => { timer = null; cleanup(); startTimelineDrag(c, track, blockDragOpts(c, block), t0X, t0Y, ev => ev.touches[0].clientX, ev => ev.touches[0].clientY); }, 300);
    function cleanup() {
      block.removeEventListener('touchmove', onEarlyMove);
      block.removeEventListener('touchend', onEarlyEnd);
    }
    function onEarlyMove(ev) {
      if (!timer) return;
      const t = ev.touches[0];
      if (Math.abs(t.clientY - t0Y) > 8 || Math.abs(t.clientX - t0X) > 8) { clearTimeout(timer); timer = null; cleanup(); }
    }
    function onEarlyEnd() { if (timer) { clearTimeout(timer); timer = null; } cleanup(); }
    block.addEventListener('touchmove', onEarlyMove, {passive: true});
    block.addEventListener('touchend', onEarlyEnd, {once: true});
  }, {passive: true});

  resizeHandle.addEventListener('mousedown', e => {
    e.preventDefault(); e.stopPropagation();
    startResize(c, block, metaEl, e.clientY, ev => ev.clientY);
  });
  resizeHandle.addEventListener('touchstart', e => {
    e.stopPropagation();
    const t0Y = e.touches[0].clientY;
    let timer = setTimeout(() => { timer = null; cleanup(); startResize(c, block, metaEl, t0Y, ev => ev.touches[0].clientY); }, 300);
    function cleanup() {
      resizeHandle.removeEventListener('touchmove', onEarlyMove);
      resizeHandle.removeEventListener('touchend', onEarlyEnd);
    }
    function onEarlyMove() { if (timer) { clearTimeout(timer); timer = null; cleanup(); } }
    function onEarlyEnd() { if (timer) { clearTimeout(timer); timer = null; } cleanup(); }
    resizeHandle.addEventListener('touchmove', onEarlyMove, {passive: true});
    resizeHandle.addEventListener('touchend', onEarlyEnd, {once: true});
  }, {passive: true});

  return block;
}

// Block-specific config for the shared startTimelineDrag (hq-groups.js),
// the same floating-ghost drag the group spines use. spanMin is read fresh each
// drag so a prior resize is honored; lift/ghost is the block element itself.
function blockDragOpts(c, block) {
  return {
    ghostSrc: block, liftEl: block, spanMin: c._durMin,
    onTodayCommit(snapped) {
      c._startMin = snapped;
      block.style.top = (snapped - TL_START) * TL_PX + 'px';
      scheduleCards.sort((a, b) => a._startMin - b._startMin);
      computeColumns(scheduleCards);
      applyColumnLayout(scheduleCards, currentTrack);
      saveStartTime(c.id, c._startMin);
    },
    onClick() { openCardDialog(c.id, () => load(weekStart), 'hq'); },
  };
}

function startResize(c, block, metaEl, startClientY, getY) {
  const startDur = c._durMin;
  function onMove(ev) {
    const delta = getY(ev) - startClientY;
    const snapped = Math.max(SNAP, snapMin(startDur + delta / TL_PX));
    c._durMin = snapped;
    block.style.height = Math.max(13, snapped * TL_PX - 6) + 'px';
    metaEl.querySelector('.dur-lbl').textContent = durLabel(snapped);
  }
  async function onUp() {
    document.removeEventListener('mousemove', onMove);
    document.removeEventListener('mouseup', onUp);
    document.removeEventListener('touchmove', onMove);
    document.removeEventListener('touchend', onUp);
    c.estimated_time = c._durMin;
    await saveEstimatedTime(c.id, c._durMin);
  }
  document.addEventListener('mousemove', onMove);
  document.addEventListener('mouseup', onUp);
  document.addEventListener('touchmove', onMove, {passive: false});
  document.addEventListener('touchend', onUp);
}

function computeColumns(cards) {
  const sorted = [...cards].sort((a, b) => a._startMin - b._startMin);
  const laneEnds = [];
  sorted.forEach(c => {
    let lane = laneEnds.findIndex(end => end <= c._startMin);
    if (lane === -1) { lane = laneEnds.length; laneEnds.push(0); }
    laneEnds[lane] = c._startMin + c._durMin;
    c._laneIdx = lane;
  });
  sorted.forEach(c => {
    const cEnd = c._startMin + c._durMin;
    let max = c._laneIdx;
    sorted.forEach(o => {
      if (o !== c && o._startMin < cEnd && o._startMin + o._durMin > c._startMin)
        max = Math.max(max, o._laneIdx);
    });
    c._totalLanes = max + 1;
  });
}

// Drop one sub-step from a card's breakdown: remove the node, bridge its
// prerequisites straight to its dependents (so the chain stays connected), then
// re-pick the active node by the first-open rule. Mutates the passed card.
function pruneNode(card, id) {
  const g = card.nudge && card.nudge.graph;
  if (!g || !g.nodes) return;
  const edges = g.edges || [];
  const pres = edges.filter(e => e.to === id).map(e => e.from);
  const deps = edges.filter(e => e.from === id).map(e => e.to);
  g.edges = edges.filter(e => e.from !== id && e.to !== id);
  pres.forEach(p => deps.forEach(d => {
    if (!g.edges.some(e => e.from === p && e.to === d)) g.edges.push({from: p, to: d});
  }));
  g.nodes = g.nodes.filter(x => x.id !== id);
  const byId = {}; g.nodes.forEach(n => { byId[n.id] = n; });
  const pre = {}; g.edges.forEach(e => (pre[e.to] = pre[e.to] || []).push(e.from));
  // The event block can be active too -- its start is itself a nudge point
  // (card-graph.js firstOpen has the same no-exclusion rule).
  const open = g.nodes.find(n => !n.done &&
    (pre[n.id] || []).every(p => !byId[p] || byId[p].done));
  card.nudge.active_node = open ? open.id : null;
  // Re-derive estimated_time/prep_time from what's left (estimated_time = prep
  // + work, event block = terminal node) -- otherwise a stale total survives
  // the deletion and only shows up once the breakdown collapses to a single
  // node (hasBreakdown drops the group-span recompute that was masking it).
  const eventNode = g.nodes.find(n => n.is_event_start);
  const work = eventNode ? (eventNode.est_min || 0) : 0;
  const prep = g.nodes.filter(n => !n.is_event_start)
    .reduce((sum, n) => sum + (n.est_min || 0), 0);
  card.prep_time = prep;
  card.estimated_time = prep + work;
}

// X-button handler on a timeline sub-step: prune it locally for an instant
// redraw, then persist the same prune against the authoritative rd.json.
function deleteSub(c, nd, track) {
  pruneNode(c, nd.id);
  redrawCards(track);
  patchCard(c.id, card => pruneNode(card, nd.id));
}

function applyColumnLayout(cards, track) {
  const GAP = 3;
  cards.forEach(c => {
    const el = track.querySelector(`[data-id="${c.id}"]`);
    if (!el) return;
    const n = c._totalLanes || 1;
    const idx = c._laneIdx || 0;
    if (n === 1) {
      el.style.left = GAP + 'px';
      el.style.right = GAP + 'px';
      el.style.width = '';
    } else {
      const pct = 100 / n;
      el.style.left = `calc(${idx * pct}% + ${GAP}px)`;
      el.style.width = `calc(${pct}% - ${GAP * 2}px)`;
      el.style.right = 'auto';
    }
  });
}

// Greedy lane packing so overlapping items share horizontal space. Writes
// _lane / _lanes onto each item (generic over blocks or sub-steps). Used by the
// group renderer in hq-groups.js (same global scope, loaded after this file).
function assignLanes(items, getStart, getEnd) {
  const sorted = [...items].sort((a, b) => getStart(a) - getStart(b));
  const laneEnds = [];
  sorted.forEach(it => {
    let lane = laneEnds.findIndex(end => end <= getStart(it));
    if (lane === -1) { lane = laneEnds.length; laneEnds.push(0); }
    laneEnds[lane] = getEnd(it);
    it._lane = lane;
  });
  sorted.forEach(it => {
    const e = getEnd(it);
    let max = it._lane;
    sorted.forEach(o => {
      if (o !== it && getStart(o) < e && getEnd(o) > getStart(it)) max = Math.max(max, o._lane);
    });
    it._lanes = max + 1;
  });
}

// A row card's notes are the one part that shrinks (hq.css), so on a short
// card they can be squeezed below one line and paint a sliver over the due
// time. CSS cannot drop an item that does not fit, so measure: under one full
// line, hide it.
function hideCutNotes() {
  document.querySelectorAll('.hq-list-row .hq-card-notes').forEach(el => {
    el.style.visibility = '';
    const line = parseFloat(getComputedStyle(el).lineHeight) || el.scrollHeight;
    if (el.clientHeight + 1 < line) el.style.visibility = 'hidden';
  });
}
window.addEventListener('resize', hideCutNotes);
