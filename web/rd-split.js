// /rd on a desktop or a sideways phone: three columns, their splitters and the
// calendar auto-fit (rd-split.css).
//
// Books + reminders, date + calendar, notes; the board under all three. Three
// handles move the lines between them:
//   --rd-x1, --rd-x2  where the calendar column starts and ends
//   --rd-band-h       the band's height; not set by hand = its tallest column,
//                     but at most 40% of a short window
// All are kept as fractions of the window in localStorage (rd.split3), so a
// resized window keeps the proportions. Double-click a handle to reset it.
//
// Auto-fit: the calendar's date size and pill size follow its cells. With no
// band height set the date only SHRINKS, to fit a narrow column or a short
// window's rows; with one set, it grows to fill the taller cells as well.

const RD_SPLIT_KEY = 'rd.split3';           // rd.split held the two-column sizes
const RD_DESK = window.matchMedia(
  '(min-width: 1000px), (orientation: landscape) and (min-width: 640px)');
const RD_MIN_LEFT = 200, RD_MIN_CAL = 260, RD_MIN_RIGHT = 240;   // px at 1000px, less below
const RD_X = { a: 0.25, b: 0.6 };              // the lines' own places, as in rd-split.css
const RD_MIN_BOARD = 160;                      // px of board above the nav
const RD_MIN_CELL = 30;                        // px, smallest calendar row
const RD_BAND_SHARE = 0.4;                     // of the window, the most the band takes by itself

let _rdSplit = _rdLoadSplit();
let _rdCalBaseFs = 0;
let _rdCalOwnH = 0;                            // the calendar's height before any band fits it

function _rdLoadSplit() {
  try { return JSON.parse(localStorage.getItem(RD_SPLIT_KEY)) || {}; } catch (e) { return {}; }
}
function _rdSaveSplit() {
  try { localStorage.setItem(RD_SPLIT_KEY, JSON.stringify(_rdSplit)); } catch (e) { /* private mode: sizes just do not persist */ }
}

function _rdVar(name) {
  return parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name)) || 0;
}
function _rdCalRows() {
  const cal = document.getElementById('rd-calendar');
  return cal ? Math.max(4, Math.ceil(cal.children.length / 7)) : 6;
}

// Each line keeps its neighbours' columns at their smallest or wider.
function _rdClampX(px, line) {
  const w = window.innerWidth;
  const at = k => (_rdSplit[k] || RD_X[k]) * w;
  const k = Math.min(1, w / 1000);
  const [lo, hi] = line === 'a'
    ? [k * RD_MIN_LEFT, at('b') - k * RD_MIN_CAL]
    : [at('a') + k * RD_MIN_CAL, w - k * RD_MIN_RIGHT];
  return Math.max(lo, Math.min(px, hi));
}
function _rdClampTop(px) {
  const lo = Math.max(_rdVar('--date-h') + _rdCalRows() * RD_MIN_CELL,
    _rdVar('--books-bar-h') + RD_MIN_CELL);
  const hi = window.innerHeight - _rdVar('--nav-h') - RD_MIN_BOARD;
  return Math.max(lo, Math.min(px, hi));
}

// Publish the stored split as CSS vars (three columns) or clear it (two halves).
function rdApplySplit() {
  const root = document.documentElement;
  const desk = RD_DESK.matches;
  root.classList.toggle('rd-split-on', desk);
  for (const [line, name] of [['a', '--rd-x1'], ['b', '--rd-x2']]) {
    if (desk && _rdSplit[line]) {
      root.style.setProperty(name, _rdClampX(_rdSplit[line] * window.innerWidth, line) + 'px');
    } else root.style.removeProperty(name);
  }
  renderDate();
  rdFitCalendar();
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

// The band's height: the one set by hand, else the tallest column's own, less on
// a short window so the cards keep the most of it. The left column is measured
// with its fill off, so the band can shrink again. True = the calendar's rows
// are not their own height, so the date has to be fitted to them.
function rdFitBand() {
  const root = document.documentElement;
  root.classList.remove('rd-filled');
  if (!RD_DESK.matches) { root.style.removeProperty('--rd-band-h'); return false; }
  const h = id => document.getElementById(id).offsetHeight;
  const rem = document.getElementById('reminders-bar');
  _capBar(rem);
  const books = h('books-bar');
  const own = Math.max(h('rd-date') + _rdCalOwnH, books + rem.offsetHeight);
  const band = _rdClampTop(_rdSplit.top ? _rdSplit.top * window.innerHeight
    : Math.min(own, RD_BAND_SHARE * window.innerHeight));
  root.style.setProperty('--rd-band-h', band + 'px');
  const chip = rem.firstElementChild ? rem.firstElementChild.offsetHeight : 0;
  if (chip) {
    const room = band - books - (rem.offsetHeight - rem.clientHeight);
    root.style.setProperty('--rem-chip-h', room / Math.max(1, Math.floor(room / chip)) + 'px');
  }
  root.classList.add('rd-filled');
  return !!_rdSplit.top || band < h('rd-date') + _rdCalOwnH;
}

// Size the pills to the cell's width, pack them, then size the date to what
// is left. Packing depends only on width and the date only on height, so one
// pass settles it. Called from buildCalendar in place of packCalDots.
function rdFitCalendar() {
  const cal = document.getElementById('rd-calendar');
  if (!cal) return;
  if (!RD_DESK.matches) {
    cal.style.fontSize = '';
    cal.style.removeProperty('--cal-dot-fit');
    packCalDots();
    rdFitBand();
    _syncCalH();
    return;
  }
  if (!_rdCalBaseFs) {
    cal.style.fontSize = '';
    _rdCalBaseFs = parseFloat(getComputedStyle(cal).fontSize) || 21;
  }
  const cellW = cal.clientWidth / 7;
  cal.style.setProperty('--cal-dot-fit', Math.max(4, Math.min(10, Math.round(cellW / 26))) + 'px');
  packCalDots();
  // Two bold mono digits are ~1.2em wide; keep a margin either side.
  cal.style.fontSize = Math.max(10, Math.floor(Math.min(_rdCalBaseFs, cellW * 0.4))) + 'px';
  document.documentElement.classList.remove('rd-filled');
  _rdCalOwnH = cal.offsetHeight;
  if (rdFitBand()) {
    const rowH = cal.clientHeight / _rdCalRows();
    let dotsH = 0;
    cal.querySelectorAll('.cal-dots').forEach(d => { dotsH = Math.max(dotsH, d.offsetHeight); });
    const cell = cal.querySelector('.cal-d');
    const cs = cell ? getComputedStyle(cell) : null;
    const chrome = cs ? parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom)
      + parseFloat(cs.borderBottomWidth) : 17;
    const widest = _rdSplit.top ? cellW * 0.4 : parseFloat(cal.style.fontSize);
    const fs = Math.min(widest, (rowH - chrome - dotsH) * 0.85);
    cal.style.fontSize = Math.max(10, Math.floor(fs)) + 'px';
  }
  _syncCalH();
}

let _rdFitQueued = false;
function _rdQueueFit() {
  if (_rdFitQueued) return;
  _rdFitQueued = true;
  requestAnimationFrame(() => { _rdFitQueued = false; rdApplySplit(); });
}

// line: 'a' or 'b' (a vertical handle) or 'top' (the horizontal one).
function _rdWireHandle(el, line) {
  const axis = line === 'top' ? 'y' : 'x';
  function move(e) {
    if (line === 'top') _rdSplit.top = _rdClampTop(e.clientY) / window.innerHeight;
    else _rdSplit[line] = _rdClampX(e.clientX, line) / window.innerWidth;
    _rdQueueFit();
  }
  function end() {
    el.classList.remove('active');
    document.body.classList.remove('rd-resizing', 'rd-resizing-x', 'rd-resizing-y');
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', end);
    window.removeEventListener('pointercancel', end);
    _rdSaveSplit();
  }
  // Window listeners, no setPointerCapture: same reason as wireCalendarSwipe.
  el.addEventListener('pointerdown', e => {
    e.preventDefault();
    el.classList.add('active');
    document.body.classList.add('rd-resizing', 'rd-resizing-' + axis);
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', end);
    window.addEventListener('pointercancel', end);
  });
  el.addEventListener('dblclick', () => {
    delete _rdSplit[line];
    _rdSaveSplit();
    rdApplySplit();
  });
}

(function initRdSplit() {
  for (const [cls, line] of [['rd-split-v rd-split-v1', 'a'], ['rd-split-v', 'b'],
                             ['rd-split-h', 'top']]) {
    const el = document.createElement('div');
    el.className = cls;
    el.title = 'drag to resize, double-click to reset';
    document.body.appendChild(el);
    _rdWireHandle(el, line);
  }
  RD_DESK.addEventListener('change', rdApplySplit);
  // A bar above or below the calendar changing height (a reminder added, the
  // webfont landing) resizes a fixed-height calendar; refit when its box moves.
  const cal = document.getElementById('rd-calendar');
  if (cal && typeof ResizeObserver !== 'undefined') {
    let last = '';
    new ResizeObserver(() => {
      const key = cal.clientWidth + 'x' + (_rdSplit.top ? cal.clientHeight : 0);
      if (key !== last) { last = key; _rdQueueFit(); }
    }).observe(cal);
  }
  window.addEventListener('resize', _rdQueueFit);
  rdApplySplit();
})();
