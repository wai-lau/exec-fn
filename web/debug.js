let profileNotes = [];

function renderProfile() {
  const el = document.getElementById('dbg-profile');
  if (!profileNotes.length) { el.innerHTML = '<div class="dbg-empty">no notes</div>'; return; }
  el.innerHTML = '';
  [...profileNotes].reverse().forEach((n, revIdx) => {
    const idx = profileNotes.length - 1 - revIdx;
    const row = document.createElement('div');
    row.className = 'dbg-note';
    const dateSpan = document.createElement('span');
    dateSpan.className = 'dbg-note-date';
    dateSpan.textContent = n.date || '';
    const textSpan = document.createElement('span');
    textSpan.className = 'dbg-note-text';
    textSpan.textContent = n.note;
    const xBtn = document.createElement('button');
    xBtn.className = 'dbg-note-x';
    xBtn.textContent = '×';
    xBtn.title = 'edit';
    xBtn.onclick = () => enterEditMode(row, idx);
    row.append(dateSpan, textSpan, xBtn);
    el.appendChild(row);
  });
}

function enterEditMode(row, idx) {
  const n = profileNotes[idx];
  row.innerHTML = '';
  const dateSpan = document.createElement('span');
  dateSpan.className = 'dbg-note-date';
  dateSpan.textContent = n.date || '';
  const textarea = document.createElement('textarea');
  textarea.className = 'dbg-note-edit';
  textarea.value = n.note;
  textarea.rows = Math.max(2, Math.ceil(n.note.length / 72));
  const actions = document.createElement('div');
  actions.className = 'dbg-note-actions';
  const saveBtn = document.createElement('button');
  saveBtn.className = 'dbg-note-save';
  saveBtn.textContent = '✓';
  saveBtn.title = 'save';
  saveBtn.onclick = async () => {
    const text = textarea.value.trim();
    if (text) await patchNote(n, text, saveBtn);
  };
  const delBtn = document.createElement('button');
  delBtn.className = 'dbg-note-del';
  delBtn.textContent = '×';
  delBtn.title = 'delete';
  delBtn.onclick = () => patchNote(n, null, delBtn);
  textarea.addEventListener('keydown', e => {
    if (e.key === 'Escape') renderProfile();
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); saveBtn.click(); }
  });
  actions.append(saveBtn, delBtn);
  row.append(dateSpan, textarea, actions);
  textarea.focus();
  textarea.select();
}

// Change one note on the server (`text` null deletes it) and draw the list it answers with,
// which also has what Exec noted since this page loaded. On a failure the row stays open.
async function patchNote(was, text, btn) {
  const r = await fetch('/api/context', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ was: was, note: text }),
  }).catch(() => null);
  if (!r || !r.ok) {
    btn.textContent = '!';
    btn.title = r && r.status === 409 ? 'this note has changed: reload the page'
      : 'not saved: try again';
    return;
  }
  profileNotes = (await r.json()).notes;
  renderProfile();
}

async function renderProfileSection(ctxRes) {
  if (!ctxRes.ok) return;
  const ctx = await ctxRes.json();
  profileNotes = ctx.notes || [];
  renderProfile();
}

async function renderLogs(logRes) {
  if (!logRes.ok) return;
  const data = await logRes.json();
  const files = data.files || [];
  document.getElementById('dbg-logs').innerHTML = files.map((f, i) => {
    const entries = f.entries || [];
    const isToday = false;  // activity logs pre-minimized
    return `<div class="dbg-log-file">
      <div class="dbg-log-hdr" onclick="toggleLog(${i})">
        <span class="dbg-log-toggle" id="tog-${i}">${isToday ? '▼' : '▶'}</span>
        <span>${f.name}</span>
        <span style="opacity:0.35">(${entries.length})</span>
      </div>
      <div class="dbg-log-entries${isToday ? ' open' : ''}" id="log-${i}">
        ${entries.length ? entries.slice().reverse().map(e => {
          const ts = e.ts ? new Date(e.ts).toLocaleTimeString('en-US',{hour:'2-digit',minute:'2-digit'}) : '';
          const meta = e.action === 'moved' ? `${e.from_col||'?'}→${e.to_col||'?'}` : (e.column || e.day || '');
          return `<div class="dbg-entry">
            <span class="dbg-entry-ts">${ts}</span>
            <span class="dbg-entry-action">${esc(e.action||'')}</span>
            <span class="dbg-entry-title">${esc(e.title||'')}</span>
            <span class="dbg-entry-meta">${esc(meta)}</span>
          </div>`;
        }).join('') : '<div class="dbg-empty">empty</div>'}
      </div>
    </div>`;
  }).join('') || '<div class="dbg-empty">no logs</div>';
}

/* Cron output, newest day first, one collapsible block per job.
 *
 * Collapsed by default like every other section here: on a good night these are
 * four lines saying nothing happened, and the reason to open the page is the
 * night that was not good. */
async function renderCron(cronRes) {
  if (!cronRes.ok) return;
  const data = await cronRes.json();
  const days = data.days || [];
  const el = document.getElementById('dbg-cron');
  if (!days.length) {
    el.innerHTML = '<div class="dbg-empty">no cron output yet</div>';
    return;
  }
  el.innerHTML = days.map((d, i) => {
    const jobs = d.jobs || [];
    const names = jobs.map(j => j.job).join(', ');
    return `<div class="dbg-log-file">
      <div class="dbg-log-hdr" onclick="toggleCron(${i})">
        <span class="dbg-log-toggle" id="ctog-${i}">▶</span>
        <span>${esc(d.day)}</span>
        <span style="opacity:0.35">(${esc(names)})</span>
      </div>
      <div class="dbg-log-entries" id="cron-${i}">
        ${jobs.map(j => `<div class="dbg-cron-job">${esc(j.job)}</div>
          <pre class="dbg-cron-out">${esc(j.text || '')}</pre>`).join('')}
      </div>
    </div>`;
  }).join('');
}

function toggleCron(i) {
  const box = document.getElementById('cron-' + i);
  const tog = document.getElementById('ctog-' + i);
  const open = box.classList.toggle('open');
  tog.textContent = open ? '▼' : '▶';
}

async function renderMtg(mtgRes) {
  if (!mtgRes.ok) return;
  const data = await mtgRes.json();
  const sessions = (data.sessions || []);
  const el = document.getElementById('dbg-mtg');
  if (!sessions.length) { el.innerHTML = '<div class="dbg-empty">no mtg sessions</div>'; return; }
  el.innerHTML = sessions.map((s, si) => {
    const started = s.started_at ? new Date(s.started_at).toLocaleString('en-US', {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}) : s.id;
    const exchanges = (s.exchanges || []);
    const open = false;  // mtg logs pre-minimized
    return `<div class="dbg-log-file">
      <div class="dbg-log-hdr" onclick="toggleLog('mtg-${si}')">
        <span class="dbg-log-toggle" id="tog-mtg-${si}">${open ? '▼' : '▶'}</span>
        <span>${started}</span>
        <span style="opacity:0.35">(${exchanges.length})</span>
      </div>
      <div class="dbg-log-entries${open ? ' open' : ''}" id="log-mtg-${si}">
        ${exchanges.length ? exchanges.map(e => `<div class="dbg-mtg-entry">
          <div class="dbg-mtg-ts">${e.ts ? new Date(e.ts).toLocaleTimeString('en-US',{hour:'2-digit',minute:'2-digit'}) : ''}</div>
          <div class="dbg-mtg-user">${esc(e.user || '')}</div>
          <div class="dbg-mtg-assistant">${esc(e.assistant || '')}</div>
        </div>`).join('') : '<div class="dbg-empty">empty</div>'}
      </div>
    </div>`;
  }).join('');
}

async function renderTarot(tarotRes) {
  const tEl = document.getElementById('dbg-tarot');
  if (!tarotRes.ok) { tEl.innerHTML = '<div class="dbg-empty">unavailable</div>'; return; }
  const data = await tarotRes.json();
  const readings = (data.readings || []);
  if (!readings.length) { tEl.innerHTML = '<div class="dbg-empty">no readings</div>'; return; }
  tEl.innerHTML = readings.slice().reverse().map((r, ri) => {
    const when = r.saved_at ? new Date(r.saved_at).toLocaleString('en-US', {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}) : '';
    const sigName = r.significator && r.significator.name ? r.significator.name : null;
    const cards = (r.spread && r.spread.cards) || [];
    const cardsHtml = cards.map(c =>
      `<span class="dbg-tarot-card"><span class="pos">${esc(c.position_label || c.position || '')}:</span> ${esc(c.name || c.card_id || '')}${c.reversed ? ' <span class="rev">(rev)</span>' : ''}</span>`
    ).join('');
    const msgs = (r.messages || []).map(m => {
      const content = typeof m.content === 'string' ? m.content : JSON.stringify(m.content);
      const s = content.trim();
      if (m.role === 'user' && s.startsWith('[') && s.endsWith(']')) {
        return `<div class="dbg-tarot-msg dbg-tarot-event">${esc(s)}</div>`;
      }
      const cls = m.role === 'assistant' ? 'dbg-tarot-asst' : 'dbg-tarot-user';
      return `<div class="dbg-tarot-msg ${cls}">${esc(content)}</div>`;
    }).join('');
    const open = false;  // tarot readings pre-minimized
    const spreadType = (r.spread && r.spread.type) || 'no spread';
    return `<div class="dbg-log-file">
      <div class="dbg-log-hdr" onclick="toggleLog('tarot-${ri}')">
        <span class="dbg-log-toggle" id="tog-tarot-${ri}">${open ? '▼' : '▶'}</span>
        <span>${when}</span>
        <span style="opacity:0.35">${esc(spreadType)}${sigName ? ' · sig ' + esc(sigName) : ''} (${(r.messages||[]).length})</span>
      </div>
      <div class="dbg-log-entries${open ? ' open' : ''}" id="log-tarot-${ri}">
        ${sigName ? `<div class="dbg-tarot-sig">Significator: ${esc(sigName)}</div>` : ''}
        ${cardsHtml ? `<div class="dbg-tarot-cards">${cardsHtml}</div>` : ''}
        ${msgs || '<div class="dbg-empty">no messages</div>'}
      </div>
    </div>`;
  }).join('');
}

async function loadDebug() {
  const [ctxRes, logRes, cronRes, mtgRes, tarotRes] = await Promise.all([
    fetch('/api/context'),
    fetch('/api/debug/logs'),
    fetch('/api/debug/cron'),
    fetch('/api/mtg/log'),
    fetch('/api/tarot/readings'),
  ]);
  await renderProfileSection(ctxRes);
  await renderCron(cronRes);
  await renderLogs(logRes);
  await renderMtg(mtgRes);
  await renderTarot(tarotRes);
}

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

// called from inline onclick in the rendered log headers
function toggleLog(i) {
  const el = document.getElementById('log-'+i);
  const tog = document.getElementById('tog-'+i);
  el.classList.toggle('open');
  tog.textContent = el.classList.contains('open') ? '▼' : '▶';
}


loadDebug().finally(() => document.querySelector('.dbg-wrap').classList.add('ready'));
