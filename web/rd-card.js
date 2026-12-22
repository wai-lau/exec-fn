/* global cardStyle */
// One card's face on the /rd board: its dates, its note preview, its markup.
// Same global scope as rd.js (loaded before it via <script>, not modules).
function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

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
  return iso
    && (new Date(iso.includes('T') ? iso : iso + 'T00:00:00') - new Date()) / 86400000 <= 3;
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

// A color-mix() fill computes to "color(srgb r g b / a)" with 0-1 channels, never
// to the rgb form: unread, a bright cyan card was judged as black and got a white date.
function _parseRGB(str) {
  const s = (str || '').match(/^color\(srgb ([^)]+)\)/);
  if (s) {
    const [r, g, b, a = 1] = s[1].split(/[ /]+/).map(Number);
    return { r: r * 255, g: g * 255, b: b * 255, a };
  }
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
  return String(c.notes || c.description || '')
    .replace(/\[\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}\]\s*/g, '').trim();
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
  const tc = !hasStyle ? 'hsl(var(--green-hsl) / 0.45)'
    : dark ? 'rgba(255,255,255,0.6)' : 'rgba(0,0,0,0.8)';
  const displayDate = cardDate(c);
  const urgent = isUrgent(displayDate);
  // late in either live column -- hq holds overdue work too (rolled-over cards)
  // ...or scheduled for a day AFTER its due date: the plan already misses it
  // (owner rule, 2026-11-28: a due date earlier than the scheduled date shows
  // red with an exclamation mark). /hq flags the same case per day row (hq-core.js).
  const schedLate = !!(displayDate && c.scheduled_day
    && c.scheduled_day > displayDate.slice(0, 10));
  const overdue = (c.column === 'rd' || c.column === 'hq')
    && (isOverdue(displayDate) || schedLate);
  const dueSoon = !overdue && isDueSoon(displayDate);
  const dateLabel = displayDate ? fmtDate(displayDate) : '';
  const RECUR_LABEL = {
    week: '↺wk', 'bi-week': '↺2wk', month: '↺mo', holiday: '↺yr', birthday: '↺bday',
  };
  const recurBadge = c.recur_type
    ? `<span style="margin-left:4px">${RECUR_LABEL[c.recur_type] || '↺'}</span>` : '';
  const reminderBadge = c.is_reminder
    ? `<span style="opacity:0.4;font-size:0.55rem;margin-left:4px">[reminder]</span>` : '';
  const dateC = dueSoon ? (bright ? 'rgba(0,90,0,0.95)' : 'hsl(var(--green-hsl) / 1)')
    : bright ? (urgent ? 'rgba(0,0,0,1)' : 'rgba(30,30,30,0.75)')
    : (urgent && dark ? 'hsl(var(--green-hsl) / 1)' : tc);
  const dueAttr = dueSoon ? ' data-invert="1"' : overdue ? ' title="overdue"'
    : ` style="color:${dateC}"`;
  const due = displayDate
    ? `<div class="card-due${overdue ? ' overdue' : ''}"${dueAttr}>`
      + `${overdue ? '! ' : ''}${dateLabel}</div>`
    : '';
  const note = notePreview(c);
  const quoted = s => (s || '').replace(/"/g, '&quot;');
  return `<div class="card${hasStyle ? '' : ' plain'}" data-id="${c.id}"
      data-title="${quoted(c.title)}" data-notes="${quoted(c.notes)}" style="${bg}${border}">
    <div class="card-title" style="color:${titleC};${bright ? 'font-weight:700;' : ''}">${
      esc(c.title)}${reminderBadge}</div>
    ${note ? `<div class="card-desc" style="color:${tc}">${esc(note)}</div>` : ''}
    <div class="card-foot">
      <div class="card-badge" style="color:${tc}">${recurBadge}</div>
      ${due}
    </div>
  </div>`;
}
