/* Shared card edit dialog — used by rd, hq, directives */
(function () {
  // Inject modal HTML once
  const html = `
<style>
/* Sized to the VISIBLE viewport, not the layout one. iOS resolves vh against the
   LARGE viewport (URL bar hidden), so a 90vh box centred in it puts its own
   bottom -- the actions -- below what is actually on screen: the dialog looked
   fine in every headless check, because headless has no browser chrome at all.
   dvh tracks the real visible height; the vh line is the fallback under it.
   The bottom padding keeps the box clear of the fixed nav, which paints at
   --z-top and would otherwise cover the footer whatever its own height. */
.cd-ov { display:none; position:fixed; left:0; right:0; top:0; height:100vh; z-index:50; background:hsl(var(--scrim-hsl) / 0.45); align-items:center; justify-content:center; padding:12px; padding-bottom:calc(var(--nav-h, 56px) + 12px); box-sizing:border-box; }
@supports (height:100dvh) { .cd-ov { height:100dvh; } }
.cd-ov.open { display:flex; }
/* The dialog is modal, but the floating Exec bubble sits at --z-bubble (8999),
   far above this overlay's 50 -- so it rides on top of the scrim, and the
   moment the actions became a pinned footer it was parked squarely on the
   save button in the bottom-right corner. (No backticks in here: this whole
   block is a JS template literal.) :has() keeps this order-independent; the bubble
   and the overlay are both appended to <body> and neither owns the order. */
body:has(.cd-ov.open) #exec-bubble { display:none !important; }
.cd-box { background:hsl(var(--surface-hsl)); border:1px solid hsl(var(--green-hsl) / 0.12); border-radius:10px; padding:24px 28px; width:min(420px,92vw); font-family:'Iosevka Mayukai Monolite',monospace; font-weight:500; max-height:100%; display:flex; flex-direction:column; overflow:hidden; }
/* The CARD itself never scrolls -- .cd-body does. The actions used to be the
   last thing inside one big scrolling box, so any card tall enough to hit the
   cap (recurring + notes + a five-step breakdown does it) pushed exile/done/
   chat/save out of reach and you had to scroll the card to find them. */
.cd-body { flex:1 1 auto; min-height:0; overflow-y:auto; }
/* Every scrollbar inside the dialog is SILVER. The dialog is tinted to the
   card's own colour (.cd-dark/.cd-bright, currentColor), and the page default
   thumb is phosphor green -- so the notes box wore green on an orange card
   while the body/graph bars wore whatever that card happened to be. One
   neutral chrome across every card colour. */
.cd-body::-webkit-scrollbar,
.cd-box textarea::-webkit-scrollbar { width:8px; }
.cd-body::-webkit-scrollbar-track,
.cd-box textarea::-webkit-scrollbar-track { background:transparent; }
.cd-body::-webkit-scrollbar-thumb,
.cd-box textarea::-webkit-scrollbar-thumb { background:hsl(var(--gray-hsl) / 0.45); border-radius:999px; }
/* Firefox (no ::-webkit-scrollbar): the global chrome.css rule sets the green
   pair on * directly, so it must be beaten per-element, not by inheritance.
   Guarded the same way chrome.css guards its own, or Chrome 121+ lets the
   standard props override the webkit thumb above. */
@supports not selector(::-webkit-scrollbar) {
  .cd-box, .cd-box * { scrollbar-color: hsl(var(--gray-hsl) / 0.45) transparent; }
}
/* phones are the tight case: 48px of vertical padding is a breakdown step */
@media (max-height:900px) { .cd-box { padding:16px 18px; } }
.cd-box input[type=checkbox] { accent-color:currentColor; }
.cd-box label { display:block; font-size:var(--fs-2xs); color:hsl(var(--green-hsl) / 0.45);
  margin:12px 0 3px; text-transform:uppercase; letter-spacing:var(--tracking-wide); }
/* a checkbox row is a tap target: the height is the label's own padding, so the
   rows have no gap between them */
.cd-box label:has(> input[type=checkbox]) { padding-block:var(--space-3); }
.cd-box input,.cd-box select,.cd-box textarea { width:100%; background:rgba(255,255,255,0.03); border:1px solid hsl(var(--green-hsl) / 0.12); color:hsl(var(--green-hsl) / 1); font-family:'Iosevka Mayukai Monolite',monospace; font-weight:500; font-size:16px; padding:5px 8px; box-sizing:border-box; resize:vertical; }
.cd-box select option { background:#111; }
.cd-box textarea { min-height:56px; }
.cd-actions { display:flex; flex:0 0 auto; gap:8px; margin-top:0; padding-top:14px; justify-content:space-between; align-items:center; border-top:1px solid color-mix(in srgb, currentColor 20%, transparent); }
.cd-btn { background:none; border:1px solid hsl(var(--green-hsl) / 0.45); color:hsl(var(--green-hsl) / 0.8); font-family:'Iosevka Mayukai Monolite',monospace; font-weight:500; font-size:0.78rem; padding:4px 12px; cursor:pointer; transition:all 0.2s; }
.cd-btn:hover { border-color:hsl(var(--green-hsl) / 1); color:hsl(var(--green-hsl) / 1); }
.cd-btn-exile { border-color:hsl(var(--orange-glow-hsl) / 0.6) !important; color:hsl(var(--orange-glow-hsl) / 0.8) !important; }
.cd-btn-exile:hover { border-color:hsl(var(--orange-glow-hsl) / 1) !important; color:hsl(var(--orange-glow-hsl) / 1) !important; }
.cd-dark label { color:inherit !important; opacity:0.8; }
.cd-dark input,.cd-dark select,.cd-dark textarea { color:inherit !important; background:rgba(255,255,255,0.04) !important; border-color:rgba(255,255,255,0.12) !important; }
.cd-dark .cd-btn { border-color:rgba(255,255,255,0.25) !important; color:inherit !important; opacity:0.8; }
.cd-dark .cd-btn:hover { opacity:1; }
.cd-bright label { color:rgba(0,0,0,0.8) !important; }
.cd-bright input,.cd-bright select,.cd-bright textarea { color:rgba(0,0,0,0.85) !important; background:rgba(0,0,0,0.08) !important; border-color:rgba(0,0,0,0.18) !important; }
.cd-bright select option { background:#eee; color:#111; }
.cd-bright .cd-btn { border-color:rgba(0,0,0,0.3) !important; color:rgba(0,0,0,0.65) !important; }
.cd-bright .cd-btn:hover { border-color:rgba(0,0,0,0.7) !important; color:rgba(0,0,0,0.9) !important; }
/* Footer actions: exile alone at the LEFT edge, done in the RIGHT group -- the
   two that end a card's life used to sit side by side, a mis-tap apart. Order
   is exile, chat, done, save: save holds the corner, done stays the marked
   one, and the Exec panel's card actions (exec-choices.js CARD_ACTIONS) keep
   the same exile-then-done order. 40px tall
   (they were ~24px: under half a fingertip). Scoped to .cd-actions so the
   inline breakdown/recalculate buttons keep their small size. */
.cd-actions .cd-btn { min-height:40px; font-size:var(--fs-sm); padding:0 var(--space-5); }
/* done = the primary action, marked quietly: the dialog's own text colour, a
   full-strength border and bold, where the others wear a faded rule. (A dark
   filled chip was tried and read as too loud.) .cd-dark/.cd-bright repaint
   .cd-btn with !important at 0,2,0, hence the !important + the extra class. */
.cd-actions .cd-btn.cd-btn-done { border-color:currentColor !important; opacity:1 !important; font-weight:700; }
</style>
<div class="cd-ov" id="cd-modal" onclick="if(event.target===this)cdSave()">
  <div class="cd-box">
    <div class="cd-body">
    <label>title</label><input id="cd-title" type="text">
    <div style="display:flex;align-items:flex-start;gap:10px">
      <div style="flex:1;min-width:0">
        <label>due</label>
        <input id="cd-due" type="text" placeholder="flexible">
      </div>
      <div style="flex-shrink:0;width:72px">
        <label>prep</label>
        <input id="cd-prep" type="text" inputmode="text" title="prep time — the hands-on steps that get decomposed. format 35m or 6h" style="text-align:right">
      </div>
      <div style="flex-shrink:0;width:72px">
        <label>duration</label>
        <input id="cd-dur" type="text" inputmode="text" title="duration — the atomic occurrence you attend (class/concert/appt); 0 for a self-directed task. format 35m or 6h" style="text-align:right">
      </div>
    </div>
    <div style="display:flex;align-items:center;flex-wrap:wrap;gap:0 16px;margin-top:3px">
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;margin:0">
        <input id="cd-reminder" type="checkbox" style="width:auto">
        <span>reminder only</span>
      </label>
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;margin:0" title="don't carry this card forward if its day passes (a fixed occurrence)">
        <input id="cd-norollover" type="checkbox" style="width:auto">
        <span>no-rollover</span>
      </label>
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;margin:0">
        <input id="cd-book" type="checkbox" style="width:auto">
        <span>book</span>
      </label>
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;margin:0">
        <input id="cd-recurring" type="checkbox" style="width:auto">
        <span>recurring</span>
      </label>
    </div>
    <label id="cd-pin-row"
      style="display:none;align-items:center;gap:8px;cursor:pointer;margin:0 0 0 20px">
      <input id="cd-pin-reminder" type="checkbox" style="width:auto">
      <span>pin &mdash; <span style="opacity:0.55;font-size:0.85em">always show in bar</span></span>
    </label>
    <div id="cd-pages-wrap" style="display:none;margin-left:20px">
      <label id="cd-pages-label">pages</label>
      <div id="cd-pages-inputs" style="display:flex;align-items:center;gap:8px">
        <input id="cd-current-page" type="number" placeholder="current" min="0" style="flex:1">
        <span style="opacity:0.4;flex-shrink:0">/</span>
        <input id="cd-total-pages" type="number" placeholder="total" min="1" style="flex:1">
      </div>
    </div>
    <div id="cd-recur-wrap" style="display:none;margin-left:20px">
      <label>frequency</label>
      <select id="cd-recur">
        <option value="week">weekly</option><option value="bi-week">bi-weekly</option>
        <option value="month">monthly</option><option value="holiday">holiday (annual)</option><option value="birthday">birthday (annual)</option>
      </select>
    </div>
    <div style="display:flex;align-items:flex-start;gap:10px">
      <div id="cd-size-col" style="flex:1;min-width:0">
        <label id="cd-size-label">importance</label>
        <select id="cd-size">
          <option value="wisp">Wisp</option>
          <option value="idea">Idea</option>
          <option value="plan">Plan</option>
          <option value="commitment">Commitment</option>
        </select>
      </div>
      <div style="flex:1;min-width:0">
        <label>category</label>
        <select id="cd-cat"><option>Interfacing</option><option>Hobby</option><option>Social</option><option>Self</option></select>
      </div>
    </div>
    <label style="display:flex;justify-content:space-between;align-items:baseline">
      <span>notes</span>
      <button type="button" id="cd-breakdown" class="cd-btn" style="letter-spacing:0;text-transform:none" onclick="cdBreakdown()" title="rebuild the step breakdown from the current title, notes, prep + duration">breakdown</button>
    </label>
    <textarea id="cd-notes"></textarea>
    <label id="cd-graph-label" style="display:none;justify-content:space-between;align-items:baseline">
      <span>breakdown</span>
      <button type="button" id="cd-recalc" class="cd-btn" style="letter-spacing:0;text-transform:none" onclick="cdRecalc()">recalculate</button>
    </label>
    <div id="cd-graph" style="display:none"></div>
    </div>
    <div class="cd-actions">
      <button class="cd-btn cd-btn-exile" onclick="cdExile()">exile</button>
      <div style="display:flex;gap:8px">
        <button class="cd-btn" onclick="cdChat()">chat</button>
        <button class="cd-btn cd-btn-done" onclick="cdDone()">done</button>
        <button class="cd-btn" onclick="cdSave()">save</button>
      </div>
    </div>
  </div>
</div>`;
  document.body.insertAdjacentHTML('beforeend', html);

  let _cdId = null;
  let _cdCards = null;
  let _cdCallback = null;
  let _cdSource = 'rd';
  let _cdNudgeEdited = false;   // a breakdown step was edited since the last save
  let _cdShown = {};            // the fields as opened or last saved (_fields)
  let _cdDueShown = '';

  function _togglePages(show) {
    document.getElementById('cd-pages-wrap').style.display = show ? 'block' : 'none';
  }
  // book checkbox: page inputs appear under it (importance stays visible)
  document.getElementById('cd-book').addEventListener('change', function() {
    _togglePages(this.checked);
  });
  // reminder: show pin row + hide importance (reminders aren't sized)
  document.getElementById('cd-reminder').addEventListener('change', function() {
    document.getElementById('cd-pin-row').style.display = this.checked ? 'flex' : 'none';
    const d = this.checked ? 'none' : 'block';
    document.getElementById('cd-size-label').style.display = d;
    document.getElementById('cd-size').style.display = d;
  });
  // recurring: frequency dropdown appears under it
  document.getElementById('cd-recurring').addEventListener('change', function() {
    document.getElementById('cd-recur-wrap').style.display = this.checked ? 'block' : 'none';
  });

  // Enter saves + closes (except in the notes textarea, where it's a newline).
  document.getElementById('cd-modal').addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey && e.target.tagName !== 'TEXTAREA' &&
        e.target.tagName !== 'BUTTON' && !e.target.isContentEditable) {
      e.preventDefault();
      window.cdSave();
    }
  });

  function _parseMD(input) {
    if (!input || !input.trim()) return null;
    const s = input.trim().toLowerCase();
    const mnths = ['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec'];
    const wdays = ['sunday','monday','tuesday','wednesday','thursday','friday','saturday'];
    const now = new Date();
    let timeStr = '', dateStr = s;
    const tm = s.match(/\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)$/i);
    if (tm) {
      let h = parseInt(tm[1]), min = tm[2] ? parseInt(tm[2]) : 0;
      if (tm[3].toLowerCase()==='pm' && h<12) h+=12;
      if (tm[3].toLowerCase()==='am' && h===12) h=0;
      timeStr = `T${String(h).padStart(2,'0')}:${String(min).padStart(2,'0')}`;
      dateStr = s.slice(0, s.length - tm[0].length).trim();
    }
    let yr = now.getFullYear(), month = -1, day = 0, useDate = null;
    const wi = wdays.findIndex(d => dateStr.startsWith(d));
    if (wi >= 0) {
      let diff = wi - now.getDay(); if (diff<=0) diff+=7;
      useDate = new Date(now); useDate.setDate(now.getDate()+diff); useDate.setHours(0,0,0,0);
      month = useDate.getMonth(); day = useDate.getDate(); yr = useDate.getFullYear();
    }
    if (month<0) { const m = dateStr.match(/^(\d{1,2})[/-](\d{1,2})$/); if (m) { month=parseInt(m[1])-1; day=parseInt(m[2]); } }
    if (month<0) { const m = dateStr.match(/^([a-z]+)\s+(\d{1,2})$/); if (m) { const i=mnths.findIndex(x=>m[1].startsWith(x)); if (i>=0) { month=i; day=parseInt(m[2]); } } }
    if (month<0||!day) return null;
    if (!useDate && new Date(yr,month,day)<=now) yr++;
    if (new Date(yr,month,day).getMonth() !== month) return null;   // 13/45, 2/30
    const iso = `${yr}-${String(month+1).padStart(2,'0')}-${String(day).padStart(2,'0')}`;
    return timeStr ? iso+timeStr : iso;
  }

  function _fmt(iso) {
    if (!iso) return '';
    const hasT = iso.includes('T');
    const d = hasT ? new Date(iso) : new Date(iso+'T12:00:00');
    let s = d.toLocaleDateString('en-US',{month:'short',day:'numeric'});
    if (hasT) s += ' '+d.toLocaleTimeString('en-US',{hour:'numeric',minute:'2-digit'}).toLowerCase();
    return s;
  }

  // The date the text names, or null for an emptied field. Text nobody can read
  // throws: taken as "no date" it would erase the one the card has.
  async function _resolve(raw, size, et) {
    const q = _parseMD(raw);
    if (q !== null || !raw.trim()) return q;
    const iso = await fetch('/api/parse_date', {
      method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({text: raw.trim(), size, estimated_minutes: et || null}),
    }).then(r => r.json()).then(d => d.iso).catch(() => null);
    if (!iso) throw new Error('date not understood');
    return iso;
  }

  // Merge-patch contract: send only what was edited here (`changes`), so a note
  // Exec added, a done tap on another device or a nudge step taken while the
  // dialog was open stays on disk. A sent `nudge` replaces the stored one whole.
  // fetch() resolves on a 4xx/5xx, so a bad status is thrown: every caller goes
  // through _saving.
  async function _patch(card, changes) {
    const sent = {id: card.id, ...changes}, edited = _cdNudgeEdited;
    if (edited) sent.nudge = card.nudge;
    if (Object.keys(sent).length === 1) return;   // nothing edited: nothing to write
    _cdNudgeEdited = false;
    try {
      const r = await fetch(`/api/rd?source=${_cdSource}`, {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({cards: [sent]}),
      }).catch(() => { throw new Error('save failed (offline)'); });
      if (r.status === 410) throw new Error('this card was deleted');
      if (!r.ok) throw new Error('save failed (HTTP ' + r.status + ')');
    } catch (e) {
      _cdNudgeEdited = _cdNudgeEdited || edited;
      throw e;
    }
  }

  // The page's own toast: calToast on /rd, showToast on /hq.
  function _say(text) { (window.calToast || window.showToast)(text); }

  // Run one save. A failed one keeps the dialog open, typed text and all, and says so.
  // Returns the saved card, or null when nothing was saved.
  async function _saving(save) {
    try { return await save(); } catch (e) {
      _say(e.message + ' - card still open');
      return null;
    }
  }

  window.openCardDialog = async function(id, callback, source) {
    _cdCallback = callback || (() => {});
    _cdSource = source || 'rd';
    const data = await fetch('/api/rd?id=' + encodeURIComponent(id))
      .then(r => (r.ok ? r.json() : null)).catch(() => null);
    if (!data) { _say('could not open the card, tap it again'); return; }
    _cdCards = data.cards || [];
    const c = _cdCards.find(x => x.id === id);
    if (!c) return;
    _cdId = id;
    _cdNudgeEdited = false;
    const box = document.querySelector('.cd-box');
    if (typeof cardStyle === 'function') {
      // solidBg = opaque dialog tint — wisp/idea tints pre-blended over the
      // modal surface in chrome.css (--card-*-solid, via color-mix)
      const {bg, border, dark, solidBg} = cardStyle(c);
      const colVal = (bg.match(/;color:[^;]+/) || [''])[0].slice(1);
      const bcVal = border.includes('transparent') ? '' : border;
      box.style.cssText = [solidBg ? 'background:' + solidBg : '', colVal, bcVal].filter(Boolean).join(';');
      box.classList.toggle('cd-dark',   dark && !!bg);
      box.classList.toggle('cd-bright', !dark && !!bg);
    }
    document.getElementById('cd-title').value = c.title||'';
    document.getElementById('cd-cat').value = c.category||'Self';
    document.getElementById('cd-size').value = c.size||'idea';
    document.getElementById('cd-due').value = _cdDate(c) ? _fmt(_cdDate(c)) : '';
    document.getElementById('cd-recur').value = c.recur_type||'week';
    document.getElementById('cd-recurring').checked = !!c.recur_type;
    document.getElementById('cd-recur-wrap').style.display = c.recur_type ? 'block' : 'none';
    document.getElementById('cd-reminder').checked = !!c.is_reminder;
    document.getElementById('cd-norollover').checked = !!c.no_rollover;
    document.getElementById('cd-book').checked = !!c.is_book;
    document.getElementById('cd-pin-reminder').checked = !!c.pinned_reminder;
    document.getElementById('cd-pin-row').style.display = c.is_reminder ? 'flex' : 'none';
    document.getElementById('cd-size-col').style.display = c.is_reminder ? 'none' : 'block';
    // breakdown button only creates the FIRST breakdown; once a graph exists the
    // recalculate button (in the breakdown row) handles rebuilds, so hide it.
    const _hasG = !!(c.nudge && c.nudge.graph && c.nudge.graph.nodes && c.nudge.graph.nodes.length);
    document.getElementById('cd-breakdown').style.display = (!c.is_book && !c.is_reminder && !_hasG) ? '' : 'none';
    document.getElementById('cd-notes').value = c.notes||'';
    _togglePages(!!c.is_book);
    document.getElementById('cd-current-page').value = c.current_page ?? '';
    document.getElementById('cd-total-pages').value = c.total_pages ?? '';
    // prep + work split: estimated_time is the total, prep_time the lead-up slice.
    const _pt = c.prep_time || 0, _et = c.estimated_time || 0;
    document.getElementById('cd-prep').value = fmtDuration(_pt);
    document.getElementById('cd-dur').value = fmtDuration(_et ? Math.max(0, _et - _pt) : 0);
    _cdShown = _fields();
    _cdDueShown = document.getElementById('cd-due').value;
    // Open first so the graph can measure layout (autoscroll to the active step).
    document.getElementById('cd-modal').classList.add('open');
    const hasGraph = !!(c.nudge && c.nudge.graph && c.nudge.graph.nodes && c.nudge.graph.nodes.length);
    document.getElementById('cd-graph-label').style.display = hasGraph ? 'flex' : 'none';
    document.getElementById('cd-graph').style.display = hasGraph ? 'block' : 'none';
    if (hasGraph && typeof renderCardGraph === 'function') {
      renderCardGraph(document.getElementById('cd-graph'), c, _onStepEdit);
    } else {
      document.getElementById('cd-graph').innerHTML = '';
    }
    document.getElementById('cd-title').focus();
  };

  function _onStepEdit() { _cdNudgeEdited = true; }

  window.cdClose = function() {
    document.getElementById('cd-modal').classList.remove('open');
    const box = document.querySelector('.cd-box');
    box.style.cssText = '';
    box.classList.remove('cd-dark', 'cd-bright');
    _cdId = null;
  };

  // The date field shows the due date while unscheduled, else the scheduled
  // day (+ time): a scheduled card has no due date (scheduler.adopt_due). An
  // edit is sent as due_date and the server moves the scheduled day to it.
  function _cdDate(c) {
    if (c.due_date) return c.due_date;
    if (!c.scheduled_day) return null;
    return c.scheduled_time ? c.scheduled_day + 'T' + c.scheduled_time : c.scheduled_day;
  }

  // Every dialog field but the date, as card fields.
  function _fields() {
    const val = id => document.getElementById(id).value;
    const on = id => document.getElementById(id).checked;
    const f = {
      category: val('cd-cat'), notes: val('cd-notes').trim(),
      recur_type: on('cd-recurring') ? val('cd-recur') : null,
      is_reminder: on('cd-reminder'), no_rollover: on('cd-norollover'), is_book: on('cd-book'),
      pinned_reminder: on('cd-reminder') && on('cd-pin-reminder'),
      size: on('cd-reminder') ? null : val('cd-size'), prep_time: null,
    };
    if (val('cd-title').trim()) f.title = val('cd-title').trim();
    if (!f.is_reminder) {
      // Time = prep (lead-up) + work; estimated_time is their sum (the schedule block).
      f.prep_time = parseDuration(val('cd-prep')) || 0;
      const total = f.prep_time + (parseDuration(val('cd-dur')) || 0);
      if (total > 0) f.estimated_time = total;
    }
    if (f.is_book) {
      const page = id => { const n = parseInt(val(id)); return isNaN(n) ? null : n; };
      f.current_page = page('cd-current-page');
      f.total_pages = page('cd-total-pages');
    }
    return f;
  }

  // Save the fields that differ from what the dialog showed (_cdShown). Shared by
  // every footer button, so nothing typed is lost whichever one ends the edit. Done
  // and exile pass the column to move to; it never goes on `c`, so a save after a
  // failed move does not carry the card off the board.
  async function _collectAndPatch(column) {
    const c = _cdCards.find(x => x.id === _cdId);
    if (!c) return null;
    const f = _fields(), changes = {};
    Object.keys(f).forEach(k => { if (f[k] !== _cdShown[k]) changes[k] = f[k]; });
    const dueRaw = document.getElementById('cd-due').value;
    // The field shows a year-less rendering of the date (_fmt). Only re-parse
    // when the text actually changed -- round-tripping the untouched string
    // through _parseMD's "already passed this year -> bump" heuristic would
    // silently corrupt the year on every save that doesn't touch due date.
    if (dueRaw !== _cdDueShown) {
      changes.due_date = await _resolve(dueRaw, f.size, f.estimated_time || c.estimated_time);
    }
    await _patch(c, column ? {...changes, column} : changes);
    _cdShown = f; _cdDueShown = dueRaw;
    return Object.assign(c, changes);
  }

  window.cdSave = async function() {
    const c = await _saving(_collectAndPatch);
    if (!c) return;
    cdClose();
    _cdCallback('save');
  };

  window.cdDone = async function() {
    if (!await _saving(() => _collectAndPatch('archives'))) return;
    cdClose();
    _cdCallback('done');
  };

  // Rebuild the step breakdown from the current dialog state (title, notes,
  // prep + duration). Shared by the "breakdown" button next to notes and the
  // "recalculate" button in the breakdown row — both run the same task breakdown.
  async function _runBreakdown(btn) {
    const c = _cdCards.find(x => x.id === _cdId);
    if (!c) return;
    const prev = btn.textContent; btn.textContent = '...'; btn.disabled = true;
    try {
      const notes = document.getElementById('cd-notes').value.trim();
      const prep = parseDuration(document.getElementById('cd-prep').value) || 0;
      const duration = parseDuration(document.getElementById('cd-dur').value) || 0;
      // Persist the edited split on the card so the rebuilt graph targets it.
      c.prep_time = prep;
      if (prep + duration > 0) c.estimated_time = prep + duration;
      const r = await fetch('/api/rd/' + encodeURIComponent(_cdId) + '/recalc', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ notes, prep, duration }),
      });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const d = await r.json();
      if (d && d.nudge) {
        c.nudge = d.nudge; c.notes = notes;
        _cdNudgeEdited = false;   // the server stored this one itself
        Object.assign(_cdShown, {notes, prep_time: prep, estimated_time: c.estimated_time});
        const has = !!(c.nudge.graph && c.nudge.graph.nodes && c.nudge.graph.nodes.length);
        document.getElementById('cd-graph-label').style.display = has ? 'flex' : 'none';
        document.getElementById('cd-graph').style.display = has ? 'block' : 'none';
        document.getElementById('cd-breakdown').style.display = has ? 'none' : '';   // graph exists now -> recalculate takes over
        if (has) renderCardGraph(document.getElementById('cd-graph'), c, _onStepEdit);
      }
    } catch (e) { _say('the breakdown failed (' + e.message + ')'); }
    btn.textContent = prev; btn.disabled = false;
  }

  window.cdRecalc = function() { _runBreakdown(document.getElementById('cd-recalc')); };
  window.cdBreakdown = function() { _runBreakdown(document.getElementById('cd-breakdown')); };

  window.cdChat = async function() {
    const c = await _saving(_collectAndPatch);
    if (!c) return;
    _cdCallback('save');
    if (typeof window.openExecChat === 'function') {
      // Reference the card by its unique id (not the title, which can collide)
      // so Exec's card tools target this exact card.
      window.openExecChat('Let\'s work on card ' + c.id + (c.title ? ' ("' + c.title + '")' : '') + '.');
    }
  };

  window.cdExile = async function() {
    if (!await _saving(() => _collectAndPatch('exile'))) return;
    cdClose();
    _cdCallback('exile');
  };

})();
