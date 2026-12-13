// /oc: drive opencode on Wai's desktop. The /mtg chat shell (same template
// shape, chat-dom.js, typewriter.js), talking to /api/oc/* (routes_oc.py).
// The attached session lives on the server (/api/oc/attached), so every
// device and reload rejoins the same opencode session, like Claude Code's
// remote control. Detached (/exit, or nothing to rejoin): a tappable list.
const OC_TYPE_SPEED = 5;
let streaming = false;
let ocSession = '';
let ocCtrl = null;  // aborts the live turn's fetch when it has gone dead
let following = false;   // the live stream is a rejoin, not a prompt of ours
let stopFollow = false;  // a new prompt ended the rejoin on purpose
let hiddenAt = 0;
// The server sends a keepalive every 15s (oc_client._KEEPALIVE_S), so this
// long with no byte means the stream is dead, not slow.
const OC_DEAD_MS = 40000;

const terminal = document.getElementById('terminal');
// Follow new output only while the reader is at the bottom: scrolling up
// mid-reply stays put (owner ask, 2026-12-12); back at the bottom re-sticks.
let stick = true;
function atBottom() {
  return terminal.scrollHeight - terminal.scrollTop - terminal.clientHeight < 40;
}
terminal.addEventListener('scroll', () => { stick = atBottom(); }, { passive: true });
// A finger or wheel on the transcript lets go at once: the typer's next tick
// would otherwise yank it back (and cancel iOS momentum) before 'scroll' fires.
terminal.addEventListener('touchstart', () => { stick = false; }, { passive: true });
terminal.addEventListener('touchend', () => { stick = atBottom(); }, { passive: true });
terminal.addEventListener('wheel', (e) => { if (e.deltaY < 0) stick = false; },
                          { passive: true });
function toBottom(force) {
  if (force) stick = true;
  if (stick) terminal.scrollTop = terminal.scrollHeight;
}
const _inputBar = document.getElementById('input-bar');
const _msgInput = document.getElementById('msg-input');
function syncInputH() {
  document.documentElement.style.setProperty('--input-h', _inputBar.offsetHeight + 'px');
}
window.addEventListener('resize', syncInputH);
window.addEventListener('load', syncInputH);
syncInputH();

marked.use({ breaks: true });
function renderText(raw) {
  // sanitised: marked passes raw HTML through (DOMPurify, web/vendor/)
  return DOMPurify.sanitize(marked.parse(raw));
}

function addMsg(role, text) {
  const div = document.createElement('div');
  div.className = 'msg ' + role;
  if (role === 'assistant' || role === 'user') {
    const body = document.createElement('div');
    body.className = 'msg-body';
    body.innerHTML = renderText(text);
    div.appendChild(body);
  } else {
    div.textContent = text;
  }
  terminal.appendChild(div);
  toBottom();
  return div;
}

function toolLine(t) {
  return `[ ${t.name}${t.summary ? ' · ' + t.summary : ''} ]`;
}

function setSession(id) {
  if ((id || '') === ocSession) return;
  ocSession = id || '';
  fetch('/api/oc/attached', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({session_id: ocSession || null}),
  });
}

// Replay a session's transcript. False when the session is gone.
async function loadHistory() {
  if (!ocSession) return false;
  const r = await fetch('/api/oc/history?session=' + encodeURIComponent(ocSession));
  if (r.status === 404 || r.status === 400) return false;
  if (!r.ok) return true;  // desktop hiccup: stay attached
  for (const m of await r.json()) {
    for (const t of m.tools || []) addMsg('sys', toolLine(t));
    if (m.text) addMsg(m.role, m.text);
  }
  return true;
}

async function attach(id) {
  const keep = !stick && terminal.scrollTop;  // a re-attach mid-read keeps the place
  terminal.textContent = '';
  stick = !keep;
  setSession(id);
  if (!(await loadHistory())) {
    setSession('');
    await showPicker('[ that session is gone ]');
    return;
  }
  addMsg('sys', '[ attached. /exit to detach ]');
  if (keep) terminal.scrollTop = keep;
}

function pickerButton(label, onClick) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'oc-pick';
  b.textContent = label;
  b.addEventListener('click', onClick);
  return b;
}

// "5m" / "3h" / "2d": tells same-titled sessions apart.
function ago(ms) {
  const min = Math.max(0, Math.round((Date.now() - ms) / 60000));
  if (min < 60) return min + 'm';
  if (min < 1440) return Math.round(min / 60) + 'h';
  return Math.round(min / 1440) + 'd';
}

// The tappable session list: newest first, plus a fresh session.
async function showPicker(note) {
  const box = addMsg('sys', note || '[ sessions ]');
  const r = await fetch('/api/oc/sessions').catch(() => null);
  if (!r || !r.ok) { box.textContent = '[ desktop offline ]'; return; }
  const list = document.createElement('div');
  list.className = 'oc-picker';
  list.appendChild(pickerButton('+ new session', () => {
    terminal.textContent = '';
    addMsg('sys', '[ new session: type to start ]');
  }));
  for (const s of (await r.json()).slice(0, 15)) {
    const label = (s.title || s.id) + (s.updated ? ' · ' + ago(s.updated) : '');
    list.appendChild(pickerButton(label, () => attach(s.id)));
  }
  box.after(list);
  toBottom(true);
}

async function runCommand(text) {
  const [cmd] = text.split(/\s+/);
  if (cmd === '/exit' || cmd === '/sessions') {
    setSession('');
    terminal.textContent = '';
    await showPicker();
  } else if (cmd === '/new') {
    setSession(''); terminal.textContent = ''; addMsg('sys', '[ new session: type to start ]');
  } else if (cmd === '/stop') {
    if (!ocSession) return;
    await fetch('/api/oc/abort', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({session_id: ocSession}),
    });
    addMsg('sys', '[ stop sent ]');
  } else {
    addMsg('sys', '[ commands: /new /exit /stop ]');
  }
}

async function sendMsg() {
  const text = _msgInput.innerText.trim();
  if (!text) return;
  if (streaming && following && !text.startsWith('/')) {
    // Only watching (e.g. a long compaction): send now; opencode queues it.
    stopFollow = true;
    ocCtrl.abort();
    while (streaming) await new Promise(r => setTimeout(r, 50));
  }
  if (streaming && text !== '/stop') return;
  _msgInput.textContent = '';
  renderCaret();
  syncInputH();
  _msgInput.focus();
  if (text.startsWith('/')) { await runCommand(text); return; }
  stick = true;  // sending is a return to the conversation's end
  addMsg('user', text);
  await streamResponse(text);
}

// A local model can sit silent for a while (a cold load took over a minute,
// 2026-12-11): count the wait out loud so it doesn't read as a dead page.
// An agent turn is many steps, each a minute or two of silent thinking, so
// the count restarts after every tool line until the reply's text arrives.
function startWait(st, label = 'waiting for opencode') {
  const t0 = Date.now();
  st.waitEl = makeSys(`[ ${label} ]`);
  terminal.insertBefore(st.waitEl, st.div);
  st.waitTimer = setInterval(() => {
    st.waitEl.textContent = `[ ${label} · ${Math.round((Date.now() - t0) / 1000)}s ]`;
  }, 1000);
}

function stopWait(st) {
  clearInterval(st.waitTimer);
  if (st.waitEl) st.waitEl.remove();
  st.waitEl = null;
}

function handleFrame(data, st) {
  if (data.type === 'text' || data.type === 'tool') stopWait(st);
  if (data.type === 'session') setSession(data.id);
  else if (data.type === 'text') {
    st.text += data.delta;
    st.tw.buffered = st.text;
    st.startTyper();
  }
  else if (data.type === 'note') terminal.insertBefore(makeSys(`[ ${data.text} ]`), st.div);
  else if (data.type === 'tool') {
    terminal.insertBefore(makeSys(toolLine(data)), st.div);
    if (!st.text) startWait(st, 'opencode working');
  }
  else if (data.type === 'done') { st.final = data.text || st.text; }
  else if (data.type === 'error') st.errors.push(data.detail);
}

function makeSys(text) {
  const d = document.createElement('div');
  d.className = 'msg sys';
  d.textContent = text;
  return d;
}

async function readFrames(r, st) {
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = '';
  while (true) {
    const {done, value} = await reader.read();
    if (done) break;
    st.lastByte = Date.now();
    buf += dec.decode(value, {stream: true});
    const lines = buf.split('\n');
    buf = lines.pop();
    for (const line of lines) {
      if (!line.startsWith('data: ')) continue;
      try { handleFrame(JSON.parse(line.slice(6)), st); } catch { /* bad frame */ }
    }
  }
}

// One reply's stream onto the page: a prompt's turn (POST /api/oc/chat) or
// a rejoined one (GET /api/oc/follow). True when the stream dropped.
async function runStream(url, init, waitLabel) {
  streaming = true;
  const {div, body, cur} = chatStreamDiv(terminal, { id: 'blinkcursor' });
  const st = { div, text: '', final: '', errors: [], typing: null,
               tw: { buffered: '', displayed: '', serverDone: false, cancelled: false } };
  st.startTyper = () => {
    if (st.typing) return;
    st.typing = new Promise((resolve) => {
      twGuess(st.tw, (shown) => {
        body.innerHTML = renderText(shown);
        (body.lastElementChild || body).appendChild(cur);
        toBottom();
      }, { speed: OC_TYPE_SPEED, onDone: resolve }).start();
    });
  };
  startWait(st, waitLabel);
  ocCtrl = new AbortController();
  st.lastByte = Date.now();
  const watchdog = setInterval(() => {
    if (Date.now() - st.lastByte > OC_DEAD_MS) ocCtrl.abort();
  }, 5000);
  let lost = false;
  try {
    const r = await fetch(url, {...init, signal: ocCtrl.signal});
    if (!r.ok) throw new Error(await r.text());
    await readFrames(r, st);
    st.tw.serverDone = true;
    if (st.typing) await st.typing;
    cur.remove();
    if (st.final) body.innerHTML = renderText(st.final);
    else if (!st.text) div.remove();
    for (const e of st.errors) addMsg('sys', '[ error: ' + e + ' ]');
  } catch (e) {
    cur.remove();
    // A dropped stream (aborted above, or iOS killing it in the background)
    // loses only the live view: opencode keeps working, so catch up instead.
    lost = !!ocSession;
    if (lost) { st.tw.cancelled = true; div.remove(); }
    else div.textContent = '[error: ' + e.message + ']';
  }
  clearInterval(watchdog);
  stopWait(st);
  streaming = false;
  return lost;
}

async function streamResponse(text) {
  const lost = await runStream('/api/oc/chat', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({text, session_id: ocSession || null}),
  });
  if (lost) await resync();
}

// iOS freezes a backgrounded page's fetch and may never wake it (2026-12-12:
// replies landed in opencode while the phone showed nothing). On return, drop
// the live stream and catch up from opencode itself.
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { hiddenAt = Date.now(); return; }
  if (streaming && ocCtrl && Date.now() - hiddenAt > 3000) ocCtrl.abort();
});

async function ocBusy() {
  const r = await fetch('/api/oc/status?session=' + encodeURIComponent(ocSession))
    .catch(() => null);
  return !!(r && r.ok && (await r.json()).busy);
}

// Replay the session, then follow the turn opencode is still working, live.
// opencode saves a reply's text only when it ends, so text from before the
// rejoin shows once the turn finishes (the replay after the follow).
async function resync() {
  for (let tries = 0; ocSession && tries < 5; tries++) {
    await attach(ocSession);
    if (!ocSession || !(await ocBusy())) return;
    addMsg('sys', '[ rejoined a reply in progress ]');
    following = true;
    const lost = await runStream('/api/oc/follow?session=' + encodeURIComponent(ocSession),
                                 {}, 'opencode working');
    following = false;
    if (stopFollow) { stopFollow = false; return; }
    if (!lost) { await attach(ocSession); return; }
  }
}

const _caret = chatCaret(_msgInput, document.getElementById('input-pre'),
                         document.getElementById('input-post'));
const renderCaret = _caret.render;
const _inputCursor = document.getElementById('input-cursor');
_msgInput.addEventListener('input', () => { renderCaret(); syncInputH(); });
_msgInput.addEventListener('blur', () => { _inputCursor.style.display = 'none'; });
_msgInput.addEventListener('focus', () => {
  _inputCursor.style.display = '';
  renderCaret();
  requestAnimationFrame(() => toBottom(true));
});
_msgInput.addEventListener('keyup', renderCaret);
_msgInput.addEventListener('click', renderCaret);
document.addEventListener('selectionchange', () => {
  if (document.activeElement === _msgInput) renderCaret();
});
_msgInput.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMsg(); }
});
_msgInput.addEventListener('paste', e => {
  e.preventDefault();
  const text = (e.clipboardData || window.clipboardData).getData('text/plain');
  document.execCommand('insertText', false, text);
  renderCaret();
  syncInputH();
});
// iOS raises the keyboard only for a focus() inside a gesture (see mtg.js).
document.addEventListener('pointerdown', function onFirst(e) {
  document.removeEventListener('pointerdown', onFirst, true);
  if (e.target.closest('button, a, input, textarea, [contenteditable]')) return;
  e.preventDefault();
  _msgInput.focus({preventScroll: true});
}, { capture: true, passive: false });

(async () => {
  const h = await fetch('/api/oc/health').then(r => r.json()).catch(() => ({ok: false}));
  if (!h.ok) addMsg('sys', `[ ${h.detail || 'desktop offline'} ]`);
  else {
    const a = await fetch('/api/oc/attached').then(r => r.json()).catch(() => ({}));
    if (a.id) { ocSession = a.id; await resync(); }
    else await showPicker();
  }
  _msgInput.focus();
  renderCaret();
  requestAnimationFrame(() => { syncInputH(); toBottom(true); });
})();
