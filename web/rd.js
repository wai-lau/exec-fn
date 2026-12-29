/* global renderCard, cardDate, chipStyle, bookBarColors, boardLoadFailed, calToast */
const COLS = ['rd','hq','archives','exile'];

let cards = [];
let dragging = false;
let barSortable = null;
let archivesCollapsed = true;
let exileCollapsed = true;

// Write what this drag changed, and only that: a column for a card that changed
// column, an order for one that moved. The board sits open for hours beside /hq,
// Exec and other devices, so sending every card's column put cards moved
// elsewhere back where this tab last saw them. The server merges by id, so
// every field left out keeps its stored value. A save that failed puts the old
// place back on the cards (not on the page): they count as changed again, so the
// next save sends them even when the reload failed too.
async function save() {
  const changed = [], before = [];
  COLS.forEach(col => {
    document.querySelectorAll(`#col-${col} .card`).forEach((el, i) => {
      const c = cards.find(x => x.id === el.dataset.id);
      if (!c || (c.column === col && c.order === i)) return;
      changed.push(c.column === col ? {id: c.id, order: i} : {id: c.id, column: col, order: i});
      before.push([c, {column: c.column, order: c.order}]);
      c.column = col;
      c.order = i;
    });
  });
  if (!changed.length || await patchRd(changed)) return;
  before.forEach(([c, place]) => Object.assign(c, place));
}

// Every board write goes through here so a failed one is SAID, not swallowed:
// an unchecked fetch read a 500 or a dropped connection as saved, and the next
// reload silently put the card back. Toast + reload so the board shows what
// actually stuck (calToast lives in rd-calendar.js, same scope). Returns whether
// it saved.
async function patchRd(payload) {
  try {
    const r = await fetch('/api/rd', {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({cards: payload})});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return true;
  } catch (e) {
    calToast('save failed (' + e.message + ') - board reloaded');
    await load();
    return false;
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
  const n = `<span>(${count})</span>`;
  const hdr = toggle
    ? `<span class="col-hdr-label">${collapsed ? `▶ <span>${count}</span>` : `${label} ${n}`}</span>
       ${!collapsed ? `<button class="done-toggle" onclick="${toggle}(event)">▼</button>` : ''}`
    : `<span class="col-hdr-label">${label} ${n}</span>` + (col !== 'rd' ? ''
      : '<input id="rd-search" type="text" placeholder="search" autocomplete="off"'
        + ' spellcheck="false">');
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
  if (typeof rdFitBand === 'function') rdFitBand();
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
  if (typeof rdFitBand === 'function') rdFitBand();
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


// Sortable keeps every element it was made on until destroy(), so each rebuild
// lets go of the last one's columns first; without it the old boards pile up.
let _colDrags = [];

// ── month calendar (under the reminders/books bars) ───────────────────────
function buildBoard() {
  _colDrags.forEach(d => d.destroy());
  buildReminders();
  buildBooks();
  buildCalendar();
  // preserve per-column scroll across innerHTML rebuild
  const scrollPos = {};
  COLS.forEach(col => { const el = document.getElementById('col-'+col); if (el) scrollPos[col] = el.scrollTop; });
  // and what is typed in the search box, with its caret
  const was = document.getElementById('rd-search');
  const caret = was && was === document.activeElement ? was.selectionStart : null;
  const mainCol = col => renderCol(col).replace('<div class="col', '<div style="flex:4" class="col');
  const groupExpanded = !archivesCollapsed || !exileCollapsed;
  document.getElementById('board').innerHTML =
    ['rd','hq'].map(mainCol).join('') +
    `<div class="col-group" style="flex:${groupExpanded ? 4 : 1}">${['archives','exile'].map(renderCol).join('')}</div>`;
  COLS.forEach(col => { const el = document.getElementById('col-'+col); if (el && scrollPos[col] != null) el.scrollTop = scrollPos[col]; });
  _colDrags = COLS.map(col => {
    return Sortable.create(document.getElementById('col-'+col), {
      group:'rd', animation:120, ghostClass:'sortable-ghost',
      delay: 300, delayOnTouchOnly: true,
      onStart: () => {
        dragging = true;
        document.getElementById('board').classList.add('drag-active');
        document.body.classList.add('dragging-card');
      },
      onEnd: () => {
        document.getElementById('board').classList.remove('drag-active');
        document.body.classList.remove('dragging-card');
        dragEnded();
        // a calendar drop POSTs after this save, never beside it
        holdReload(() => save().then(flushCalDrop));
      },
    });
  });
  document.querySelectorAll('.card').forEach(el => {
    el.addEventListener('click', () => { if (!dragging) openCardDialog(el.dataset.id, () => { load(); }, 'rd'); });
  });
  initBarSortable();
  const srch = document.getElementById('rd-search');
  srch.addEventListener('input', () => filterCards(srch.value));
  if (was && was.value) { srch.value = was.value; filterCards(srch.value); }
  if (caret !== null) { srch.focus({preventScroll: true}); srch.setSelectionRange(caret, caret); }
  paintDueSoonDates();
}

function filterCards(typed) {
  const q = typed.trim().toLowerCase();
  document.querySelectorAll('#board .card').forEach(el => {
    const title = (el.dataset.title || '').toLowerCase();
    const notes = (el.dataset.notes || '').toLowerCase();
    el.classList.toggle('search-hide', !!q && !title.includes(q) && !notes.includes(q));
  });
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
    onStart: () => { dragging = true; },
    onEnd: dragEnded,
    onAdd: (evt) => {
      const id = evt.item.dataset.id;
      evt.item.remove();
      const c = cards.find(x => x.id === id);
      if (!c) return;
      c.is_reminder = true;
      holdReload(async () => {
        await save();
        await patchReminderFlag(id, true);
        buildBoard();
      });
    },
    onRemove: (evt) => {
      const id = evt.item.dataset.id;
      evt.item.remove();
      const c = cards.find(x => x.id === id);
      if (!c) return;
      c.is_reminder = false;
      holdReload(async () => {
        await new Promise(done => setTimeout(done, 80));
        const writes = [save(), patchReminderFlag(id, false)];
        buildBoard();
        await Promise.all(writes);
      });
    }
  });
}

// A reload waits while a card is held or a save is on its way: the rebuild would
// take the card out of the hand, or draw the board from before the save. load()
// notes that it was wanted and runs once when the last of them ends.
let _holds = 0;
let _reloadWanted = false;

async function holdReload(work) {
  _holds++;
  try { return await work(); } finally { _holds--; reloadIfWanted(); }
}

// the click that ends a drag still reads `dragging`, hence the 50ms
function dragEnded() {
  setTimeout(() => { dragging = false; reloadIfWanted(); }, 50);
}

function reloadIfWanted() {
  if (_reloadWanted && !dragging && !_holds) load();
}

// no-store: the JSON carries no cache headers, and iOS Safari hands a woken tab
// its own old copy. A failed reload leaves the board as it was and says so.
async function load() {
  _reloadWanted = dragging || _holds > 0;
  if (_reloadWanted) return;
  let data;
  try {
    const r = await fetch('/api/rd', {cache: 'no-store'});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    data = await r.json();
  } catch (e) {
    if (!boardLoadFailed('board', load)) calToast('could not load the board (' + e.message + ')');
    return;
  }
  // picked up or saved while the GET was on its way: this answer is already old
  _reloadWanted = dragging || _holds > 0;
  if (_reloadWanted) return;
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
  const sync = () => { _syncRemH(); _syncBooksH(); _syncCalH(); };
  const ro = new ResizeObserver(sync);
  // A bar with more than three chips keeps its capped height when the webfont
  // shrinks them, so the observer never fires and part of a fourth chip shows.
  if (document.fonts) document.fonts.addEventListener('loadingdone', sync);
  for (const id of ['reminders-bar', 'books-bar', 'rd-calendar']) {
    const el = document.getElementById(id);
    if (el) ro.observe(el);
  }
}
// exec bubble changed cards -> reload live
window.addEventListener('exec:cards-changed', () => load());

// Back in front after a real gap: edits made on /hq or another device are not
// pushed here, and a suspended tab never hears the pushes it missed. Same rule
// as /hq (hq-board.js).
let _rdHiddenAt = 0;
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') { _rdHiddenAt = Date.now(); return; }
  if (_rdHiddenAt && Date.now() - _rdHiddenAt > 30000) load();
  _rdHiddenAt = 0;
});
window.addEventListener('pageshow', e => { if (e.persisted) load(); });

wireCalendarSwipe();
buildCalendar();   // the month needs no cards: the board starts at its place, not at the top
load();
