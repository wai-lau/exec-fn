/* global cardStyle, chipStyle, bookBarColors, calToast */
const COLS = ['rd','hq','archives','exile'];

function esc(s) {
  return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}
let cards = [];
let dragging = false;
let barSortable = null;
let archivesCollapsed = true;
let exileCollapsed = true;

function fmtDate(iso) {
  if (!iso) return '';
  const d = new Date(iso.includes('T') ? iso : iso + 'T12:00:00');
  const mm = String(d.getMonth()+1).padStart(2,'0');
  const dd = String(d.getDate()).padStart(2,'0');
  if (iso.includes('T')) {
    const hh = String(d.getHours()).padStart(2,'0');
    const min = String(d.getMinutes()).padStart(2,'0');
    return `${mm}/${dd} ${hh}:${min}`;
  }
  return `${mm}/${dd}`;
}

// A date-only "2026-11-08" parses as UTC midnight -- 19:00 the evening before
// in ET -- so pin it to local midnight; a dated-and-timed one is local already.
function isUrgent(iso) {
  return iso && (new Date(iso.includes('T') ? iso : iso + 'T00:00:00') - new Date()) / 86400000 <= 3;
}

function isOverdue(iso) {
  if (!iso) return false;
  const today = new Date(); today.setHours(0,0,0,0);
  return new Date(iso.slice(0,10) + 'T00:00:00') < today;
}

function isDueSoon(iso) {
  if (!iso) return false;
  const today = new Date(); today.setHours(0,0,0,0);
  const days = (new Date(iso.slice(0,10) + 'T00:00:00') - today) / 86400000;
  return days >= 0 && days <= 5;
}

// rd float window: due within 2 weeks (includes overdue)
function isDueWithin2wk(iso) {
  if (!iso) return false;
  const today = new Date(); today.setHours(0,0,0,0);
  const days = (new Date(iso.slice(0,10) + 'T00:00:00') - today) / 86400000;
  return days <= 14;
}

function _parseRGB(str) {
  const m = (str || '').match(/rgba?\(([^)]+)\)/);
  if (!m) return null;
  const p = m[1].split(',').map(s => parseFloat(s));
  return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
}

// Effective opaque background behind el: composite each ancestor's background
// color (top -> down) until an opaque layer (or the page) is reached. Returns
// the summed {r,g,b} — e.g. a black page under a fully-transparent green
// overlay sums to black.
function _compositeBg(el) {
  const layers = [];
  for (let node = el; node; node = node.parentElement) {
    const c = _parseRGB(getComputedStyle(node).backgroundColor);
    if (c && c.a > 0) layers.push(c);
    if (c && c.a >= 1) break;
  }
  let cur = (layers.length && layers[layers.length - 1].a >= 1)
    ? layers.pop() : { r: 0, g: 0, b: 0 };  // black page fallback
  for (let i = layers.length - 1; i >= 0; i--) {
    const L = layers[i];
    cur = {
      r: L.r * L.a + cur.r * (1 - L.a),
      g: L.g * L.a + cur.g * (1 - L.a),
      b: L.b * L.a + cur.b * (1 - L.a),
    };
  }
  return cur;
}

// Due-soon (approaching, not yet late) dates: black on a light card, white on a
// dark one. Done post-insert so getComputedStyle sees the resolved tokens, and
// off the COMPOSITED background so a .card.plain -- whose colour comes from CSS
// rather than an inline style -- is judged on what it actually looks like.
//
// This used to paint the literal inverse of that background, which is why an
// approaching date on a green card came out RED: the inverse of phosphor green
// is magenta. Only a LATE date is meant to be warm; approaching should read as
// ordinary text.
function paintDueSoonDates() {
  // WCAG relative luminance; 0.179 is the crossover where black and white swap
  // places as the higher-contrast choice.
  const lin = (v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  };
  document.querySelectorAll('.card-due[data-invert]').forEach(el => {
    const bg = _compositeBg(el.closest('.card') || el);
    const L = 0.2126 * lin(bg.r) + 0.7152 * lin(bg.g) + 0.0722 * lin(bg.b);
    el.style.color = L > 0.179 ? '#000' : '#fff';
  });
}

// The card's two-line preview of its notes, minus the "[2026-10-19 11:41] "
// stamps Exec prefixes onto a note -- they spent half the preview on a date
// nobody needs on the board. The full note (stamps and all) is in the dialog.
function notePreview(c) {
  return String(c.notes || c.description || '').replace(/\[\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}\]\s*/g, '').trim();
}

// The date a card shows: its due date while unscheduled, else its scheduled
// day (+ clock time). A scheduled card carries no due date (scheduler.adopt_due).
function cardDate(c) {
  if (c.due_date) return c.due_date;
  if (!c.scheduled_day) return null;
  return c.scheduled_time ? `${c.scheduled_day}T${c.scheduled_time}` : c.scheduled_day;
}

function renderCard(c) {
  const {bg, border, dark} = cardStyle(c);
  const hasStyle = !!bg;
  const bright = hasStyle && !dark;
  const titleC = !hasStyle ? 'hsl(var(--green-hsl) / 1)' : dark ? 'inherit' : 'rgba(0,0,0,0.92)';
  const tc     = !hasStyle ? 'hsl(var(--green-hsl) / 0.45)' : dark ? 'rgba(255,255,255,0.6)' : 'rgba(0,0,0,0.8)';
  const displayDate = cardDate(c);
  const urgent = isUrgent(displayDate);
  // late in either live column -- hq holds overdue work too (rolled-over cards)
  // ...or scheduled for a day AFTER its due date: the plan already misses it
  // (owner rule, 2026-11-28: a due date earlier than the scheduled date shows
  // red with an exclamation mark). /hq flags the same case per day row (hq-core.js).
  const schedLate = !!(displayDate && c.scheduled_day && c.scheduled_day > displayDate.slice(0, 10));
  const overdue = (c.column === 'rd' || c.column === 'hq') && (isOverdue(displayDate) || schedLate);
  const dueSoon = !overdue && isDueSoon(displayDate);
  const dateLabel = displayDate ? fmtDate(displayDate) : '';
  const RECUR_LABEL = {week:'↺wk', 'bi-week':'↺2wk', month:'↺mo', holiday:'↺yr', birthday:'↺bday'};
  const recurBadge = c.recur_type ? `<span style="margin-left:4px">${RECUR_LABEL[c.recur_type]||'↺'}</span>` : '';
  const reminderBadge = c.is_reminder ? `<span style="opacity:0.4;font-size:0.55rem;margin-left:4px">[reminder]</span>` : '';
  const dateC = dueSoon ? (bright ? 'rgba(0,90,0,0.95)' : 'hsl(var(--green-hsl) / 1)') : bright ? (urgent ? 'rgba(0,0,0,1)' : 'rgba(30,30,30,0.75)') : (urgent && dark ? 'hsl(var(--green-hsl) / 1)' : tc);
  return `<div class="card${hasStyle ? '' : ' plain'}" data-id="${c.id}" data-title="${(c.title||'').replace(/"/g,'&quot;')}" data-notes="${(c.notes||'').replace(/"/g,'&quot;')}" style="${bg}${border}">
    <div class="card-title" style="color:${titleC};${bright ? 'font-weight:700;' : ''}">${esc(c.title)}${reminderBadge}</div>
    ${notePreview(c) ? `<div class="card-desc" style="color:${tc}">${esc(notePreview(c))}</div>` : ''}
    <div class="card-foot">
      <div class="card-badge" style="color:${tc}">${recurBadge}</div>
      ${displayDate ? `<div class="card-due${overdue ? ' overdue' : ''}"${dueSoon ? ' data-invert="1"' : overdue ? ' title="overdue"' : ` style="color:${dateC}"`}>${overdue ? '! ' : ''}${dateLabel}</div>` : ''}
    </div>
  </div>`;
}

async function save() {
  COLS.forEach(col => {
    document.querySelectorAll(`#col-${col} .card`).forEach((el, i) => {
      const c = cards.find(x => x.id === el.dataset.id);
      if (c) { c.column = col; c.order = i; }
    });
  });
  // Merge-patch contract: the board only ever moves cards between columns /
  // reorders within one — send just {id, column, order} per card so the
  // server's shallow merge-by-id preserves every other field untouched
  // (esp. the nudge loop's server-owned subtree, rewritten independently
  // every ~30s — a stale full-card snapshot here would silently clobber it).
  const payload = cards.map(c => ({id: c.id, column: c.column, order: c.order}));
  await patchRd(payload);
}

// Every board write goes through here so a failed one is SAID, not swallowed:
// an unchecked fetch read a 500 or a dropped connection as saved, and the next
// reload silently put the card back. Toast + reload so the board shows what
// actually stuck (calToast lives in rd-calendar.js, same scope).
async function patchRd(payload) {
  try {
    const r = await fetch('/api/rd', {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({cards: payload})});
    if (!r.ok) throw new Error('HTTP ' + r.status);
  } catch (e) {
    calToast('save failed (' + e.message + ') - board reloaded');
    await load();
  }
}

// Reminders-bar drag toggles is_reminder on one card without moving it between
// board columns — a separate minimal patch so it doesn't need to ride along
// on save(), which under the merge-patch contract owns only column/order.
async function patchReminderFlag(id, flag) {
  await patchRd([{id, is_reminder: flag}]);
}

function toggleArchives(e) { if (e) e.stopPropagation(); archivesCollapsed = !archivesCollapsed; buildBoard(); }
function toggleExile(e) { if (e) e.stopPropagation(); exileCollapsed = !exileCollapsed; buildBoard(); }

const COL_LABELS = {rd: 'r&d', hq: 'hq', archives: 'archives', exile: 'exile'};

function renderCol(col) {
  const count = cards.filter(c=>c.column===col).length;
  const isArchives = col === 'archives', isExile = col === 'exile';
  const collapsed = (isArchives && archivesCollapsed) || (isExile && exileCollapsed);
  const toggle = isArchives ? 'toggleArchives' : (isExile ? 'toggleExile' : null);
  const label = COL_LABELS[col] || col;
  const hdr = toggle
    ? `<span class="col-hdr-label">${collapsed ? `▶ <span style="opacity:0.35">${count}</span>` : `${label} <span style="opacity:0.35">(${count})</span>`}</span>
       ${!collapsed ? `<button class="done-toggle" onclick="${toggle}(event)">▼</button>` : ''}`
    : col === 'rd'
      ? `<span class="col-hdr-label">${label} <span style="opacity:0.35">(${count})</span></span><input id="rd-search" type="text" placeholder="search" autocomplete="off" spellcheck="false">`
      : `<span class="col-hdr-label">${label} <span style="opacity:0.35">(${count})</span></span>`;
  const hideFromMain = col === 'rd' || col === 'hq';
  const floatSoon = col === 'rd' || col === 'hq';
  const colCards = collapsed ? '' : cards.filter(c=>c.column===col && !(hideFromMain && (c.is_reminder || c.is_book))).sort((a,b)=>{
    if (col === 'rd') {
      // due within 2 weeks floats to top, sorted by due date (overrides manual order)
      const da = isDueWithin2wk(a.due_date), db = isDueWithin2wk(b.due_date);
      if (da !== db) return da ? -1 : 1;
      if (da && db) return a.due_date.localeCompare(b.due_date);
    } else if (floatSoon) {
      const sa = isDueSoon(cardDate(a)) ? 0 : 1, sb = isDueSoon(cardDate(b)) ? 0 : 1;
      if (sa !== sb) return sa - sb;
    }
    return a.order - b.order;
  }).map(renderCard).join('');
  return `<div class="col${collapsed?' col-collapsed':''}"${collapsed&&toggle?` onclick="${toggle}()"`:''}>
    <div class="col-hdr">${hdr}</div>
    <div class="col-list" id="col-${col}">${colCards}</div>
  </div>`;
}


function _remChipHtml(c) {
  const d = cardDate(c);
  const date = !d ? ''
    : isOverdue(d) ? ` <span class="rem-due overdue" title="overdue">! ${d.slice(5)}</span>`
    : ` <span style="opacity:0.45;font-size:0.9em">${d.slice(5)}</span>`;
  const {color, bg, border} = chipStyle(c);
  const title = esc(c.title);
  return `<div class="rem-item" data-id="${c.id}" style="color:${color};background:${bg};border:1px solid ${border}">${title}${date}</div>`;
}

// Both bars show exactly BAR_ROWS chips and scroll for the rest. A fixed
// max-height clipped a 4th chip part-way (books and reminders differ in chip
// height), so the cap is measured: the 4th chip's top edge, relative to the
// bar's content box, plus the borders when the page's reset makes it border-box.
const BAR_ROWS = 3;
function _capBar(bar) {
  bar.style.maxHeight = 'none';
  const next = bar.children[BAR_ROWS];
  if (!next) return;
  const cs = getComputedStyle(bar);
  const rows = next.getBoundingClientRect().top - bar.getBoundingClientRect().top - bar.clientTop;
  const borders = cs.boxSizing === 'border-box'
    ? parseFloat(cs.borderTopWidth) + parseFloat(cs.borderBottomWidth) : 0;
  bar.style.maxHeight = (rows + borders) + 'px';
}

function _syncRemH() {
  const bar = document.getElementById('reminders-bar');
  if (!bar) return;
  _capBar(bar);
  document.documentElement.style.setProperty('--rem-bar-h', bar.offsetHeight + 'px');
}

function buildReminders() {
  const all = cards.filter(c => c.is_reminder && c.column !== 'archives' && c.column !== 'exile')
    .sort((a, b) => (cardDate(a) || '9999') < (cardDate(b) || '9999') ? -1 : 1);
  const cutoff = new Date(); cutoff.setDate(cutoff.getDate() + 30);
  const cutoffIso = cutoff.toISOString().slice(0, 10);
  const visible = all.filter(c => c.pinned_reminder || !cardDate(c) || cardDate(c).slice(0, 10) <= cutoffIso);
  const overflow = all.filter(c => !c.pinned_reminder && cardDate(c) && cardDate(c).slice(0, 10) > cutoffIso);
  if (!all.length) { document.body.classList.remove('has-reminders'); }
  else { document.body.classList.add('has-reminders'); }
  const bar = document.getElementById('reminders-bar');
  bar.innerHTML = visible.map(_remChipHtml).join('');
  bar.querySelectorAll('.rem-item').forEach(el => {
    el.addEventListener('click', () => { if (!dragging) openCardDialog(el.dataset.id, () => { load(); }, 'rd'); });
  });
  if (overflow.length) {
    // +N on the topmost chip; if nothing is visible (every reminder is past the
    // 30-day cutoff) host it on an empty chip, or the whole bar renders blank
    // and the overflow is unreachable. Same rule as buildBooks().
    let host = bar.firstElementChild;
    if (!host) {
      host = document.createElement('div');
      host.className = 'rem-item';
      host.style.minHeight = '28px';
      bar.appendChild(host);
    }
    host.style.position = 'relative';
    host.style.overflow = 'visible';
    const btn = document.createElement('button');
    btn.className = 'rem-overflow-btn';
    btn.textContent = `+${overflow.length}`;
    btn.onclick = (e) => { e.stopPropagation(); showRemOverflow(); };
    host.appendChild(btn);
  }
  _syncRemH();
}

function showRemOverflow() {
  const all = cards.filter(c => c.is_reminder && c.column !== 'archives' && c.column !== 'exile')
    .sort((a, b) => (cardDate(a) || '9999') < (cardDate(b) || '9999') ? -1 : 1);
  const cutoff = new Date(); cutoff.setDate(cutoff.getDate() + 30);
  const cutoffIso = cutoff.toISOString().slice(0, 10);
  // same partition as buildReminders — a pinned reminder stays on the bar, so
  // it must not also be counted into, and listed by, the overflow
  const overflow = all.filter(c => !c.pinned_reminder && cardDate(c) && cardDate(c).slice(0, 10) > cutoffIso);
  const modal = document.getElementById('rem-overflow-modal');
  document.getElementById('rem-overflow-list').innerHTML = overflow.map(c => {
    const color = chipStyle(c).color;
    return `<div class="rem-ov-row" data-id="${c.id}" style="color:${color}">${esc(c.title)}<span style="opacity:0.45;margin-left:8px;font-size:0.85em">${cardDate(c).slice(5)}</span></div>`;
  }).join('');
  modal.style.display = 'flex';
  modal.querySelectorAll('.rem-ov-row').forEach(el => {
    el.addEventListener('click', () => {
      modal.style.display = 'none';
      openCardDialog(el.dataset.id, () => { load(); }, 'rd');
    });
  });
}

function _syncBooksH() {
  const bar = document.getElementById('books-bar');
  if (!bar) return;
  _capBar(bar);
  document.documentElement.style.setProperty('--books-bar-h', bar.offsetHeight + 'px');
}

// books with real progress (current_page>0 and total_pages>0) show on the bar;
// books with undefined/0 pages live only in the +N overflow.
function bookPartition() {
  const all = cards.filter(c => c.is_book && c.column !== 'archives' && c.column !== 'exile');
  const active = all.filter(c => c.current_page > 0 && c.total_pages > 0);
  const noProgress = all.filter(c => !(c.current_page > 0 && c.total_pages > 0));
  const MAX_VISIBLE = 8;
  return { visible: active.slice(0, MAX_VISIBLE), overflow: [...active.slice(MAX_VISIBLE), ...noProgress] };
}

function buildBooks() {
  const { visible, overflow } = bookPartition();
  const bar = document.getElementById('books-bar');
  if (!visible.length && !overflow.length) { document.body.classList.remove('has-books'); bar.innerHTML = ''; _syncBooksH(); return; }
  document.body.classList.add('has-books');
  bar.innerHTML = visible.map(c => {
    const pct = Math.min(100, Math.round(c.current_page / c.total_pages * 100));
    // color the chip by category, exactly like the reminder chips (_remChipHtml)
    const {color, bg, border} = chipStyle(c);
    const bk = bookBarColors(c);
    const bar_html = `<div class="book-item-bar" style="background:${bk.track}"><div class="book-item-fill" style="width:${pct}%;background:${bk.fill}"></div></div>`;
    return `<div class="book-item" data-id="${c.id}" style="color:${color};background:${bg};border:1px solid ${border}"><div class="book-item-title">${esc(c.title)}</div>${bar_html}</div>`;
  }).join('');
  bar.querySelectorAll('.book-item').forEach(el => {
    el.addEventListener('click', () => { if (!dragging) openCardDialog(el.dataset.id, () => load(), 'rd'); });
  });
  if (overflow.length) {
    // +N on the topmost chip (top-right); if nothing is visible, host it on an empty chip
    let host = bar.firstElementChild;
    if (!host) {
      host = document.createElement('div');
      host.className = 'book-item';
      host.style.minHeight = '28px';
      bar.appendChild(host);
    }
    host.style.position = 'relative';
    host.style.overflow = 'visible';
    const btn = document.createElement('button');
    btn.className = 'book-overflow-btn';
    btn.textContent = `+${overflow.length}`;
    btn.onclick = (e) => { e.stopPropagation(); showBookOverflow(); };
    host.appendChild(btn);
  }
  _syncBooksH();
}

function showBookOverflow() {
  const modal = document.getElementById('book-overflow-modal');
  const list = document.getElementById('book-overflow-list');
  list.innerHTML = bookPartition().overflow.map(c =>
    `<div class="book-ov-row" data-id="${c.id}">${esc(c.title)}</div>`
  ).join('');
  list.querySelectorAll('.book-ov-row').forEach(el => {
    el.addEventListener('click', () => {
      modal.style.display = 'none';
      openCardDialog(el.dataset.id, () => load(), 'rd');
    });
  });
  modal.style.display = 'flex';
}


// ── month calendar (under the reminders/books bars) ───────────────────────
function buildBoard() {
  buildReminders();
  buildBooks();
  buildCalendar();
  // preserve per-column scroll across innerHTML rebuild
  const scrollPos = {};
  COLS.forEach(col => { const el = document.getElementById('col-'+col); if (el) scrollPos[col] = el.scrollTop; });
  const mainCol = col => renderCol(col).replace('<div class="col', '<div style="flex:4" class="col');
  const groupExpanded = !archivesCollapsed || !exileCollapsed;
  document.getElementById('board').innerHTML =
    ['rd','hq'].map(mainCol).join('') +
    `<div class="col-group" style="flex:${groupExpanded ? 4 : 1}">${['archives','exile'].map(renderCol).join('')}</div>`;
  COLS.forEach(col => { const el = document.getElementById('col-'+col); if (el && scrollPos[col] != null) el.scrollTop = scrollPos[col]; });
  COLS.forEach(col => {
    const el = document.getElementById('col-'+col);
    if (!el) return;
    Sortable.create(el, {
      group:'rd', animation:120, ghostClass:'sortable-ghost',
      delay: 300, delayOnTouchOnly: true,
      onStart: () => { dragging = true; document.getElementById('board').classList.add('drag-active'); document.body.classList.add('dragging-card'); },
      onEnd: () => { document.getElementById('board').classList.remove('drag-active'); document.body.classList.remove('dragging-card'); setTimeout(() => { dragging = false; }, 50); save().then(flushCalDrop); }   // a calendar drop POSTs after this save, never beside it
    });
  });
  document.querySelectorAll('.card').forEach(el => {
    el.addEventListener('click', () => { if (!dragging) openCardDialog(el.dataset.id, () => { load(); }, 'rd'); });
  });
  initBarSortable();
  const srch = document.getElementById('rd-search');
  if (srch) srch.addEventListener('input', function() {
    const q = this.value.trim().toLowerCase();
    document.querySelectorAll('#col-rd .card, #col-hq .card, #col-archives .card, #col-exile .card').forEach(el => {
      const title = (el.dataset.title || '').toLowerCase();
      const notes = (el.dataset.notes || '').toLowerCase();
      el.classList.toggle('search-hide', !!q && !title.includes(q) && !notes.includes(q));
    });
  });
  paintDueSoonDates();
}

function initBarSortable() {
  const bar = document.getElementById('reminders-bar');
  if (!bar) return;
  if (barSortable) { barSortable.destroy(); barSortable = null; }
  barSortable = Sortable.create(bar, {
    group: { name: 'rd', put: true, pull: true },
    animation: 120,
    ghostClass: 'sortable-ghost',
    delay: 300, delayOnTouchOnly: true,
    onAdd: async (evt) => {
      const id = evt.item.dataset.id;
      evt.item.remove();
      const c = cards.find(x => x.id === id);
      if (c) {
        c.is_reminder = true;
        await save();
        await patchReminderFlag(id, true);
        buildBoard();
      }
    },
    onRemove: (evt) => {
      const id = evt.item.dataset.id;
      evt.item.remove();
      const c = cards.find(x => x.id === id);
      if (c) {
        c.is_reminder = false;
        setTimeout(() => { save(); patchReminderFlag(id, false); buildBoard(); }, 80);
      }
    }
  });
}

async function load() {
  const data = await (await fetch('/api/rd')).json();
  cards = data.cards || [];
  buildBoard();
}

window.addEventListener('resize', _syncRemH);
window.addEventListener('resize', _syncBooksH);
window.addEventListener('resize', buildCalendar);

// The bar heights are published as CSS vars that the calendar anchors to and
// the board offsets by, but they were only ever measured at build time and on
// resize. A bar that reflows AFTER the build — the bit webfont landing and
// changing chip height is the everyday one — left the vars holding a height the
// bar no longer had, so the calendar sat that many px below the reminders with
// a dead gap between them (6px, measured). No resize event fires for a reflow,
// so watch the elements themselves; same idiom the nav uses for --nav-h.
if (typeof ResizeObserver !== 'undefined') {
  const ro = new ResizeObserver(() => { _syncRemH(); _syncBooksH(); _syncCalH(); });
  for (const id of ['reminders-bar', 'books-bar', 'rd-calendar']) {
    const el = document.getElementById(id);
    if (el) ro.observe(el);
  }
}
// exec bubble changed cards -> reload live
window.addEventListener('exec:cards-changed', () => load());

wireCalendarSwipe();
load();
