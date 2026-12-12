// /oc: drive opencode on Wai's desktop. The /mtg chat shell (same template
// shape, chat-dom.js, typewriter.js), talking to /api/oc/* (routes_oc.py).
// The session id lives in localStorage so every device and reload continues
// the same opencode session, like Claude Code's remote control.
const OC_TYPE_SPEED = 5;
const OC_KEY = 'oc.session';
let streaming = false;
let ocSession = localStorage.getItem(OC_KEY) || '';
let ocListed = [];

const terminal = document.getElementById('terminal');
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
  terminal.scrollTop = terminal.scrollHeight;
  return div;
}

function toolLine(t) {
  return `[ ${t.name}${t.summary ? ' · ' + t.summary : ''} ]`;
}

function setSession(id) {
  ocSession = id || '';
  if (ocSession) localStorage.setItem(OC_KEY, ocSession);
  else localStorage.removeItem(OC_KEY);
}

async function loadHistory() {
  if (!ocSession) return;
  const r = await fetch('/api/oc/history?session=' + encodeURIComponent(ocSession));
  if (r.status === 404 || r.status === 400) { setSession(''); return; }
  if (!r.ok) return;
  for (const m of await r.json()) {
    for (const t of m.tools || []) addMsg('sys', toolLine(t));
    if (m.text) addMsg(m.role, m.text);
  }
}

async function listSessions() {
  const r = await fetch('/api/oc/sessions');
  if (!r.ok) { addMsg('sys', '[ desktop offline ]'); return; }
  ocListed = (await r.json()).slice(0, 10);
  if (!ocListed.length) { addMsg('sys', '[ no sessions ]'); return; }
  const rows = ocListed.map((s, i) =>
    `${i + 1}. ${s.title || s.id}${s.id === ocSession ? ' (current)' : ''}`);
  addMsg('sys', rows.join('\n') + '\n/resume N to switch');
}

async function runCommand(text) {
  const [cmd, arg] = text.split(/\s+/);
  if (cmd === '/new') {
    setSession(''); terminal.textContent = ''; addMsg('sys', '[ new session ]');
  } else if (cmd === '/sessions') {
    await listSessions();
  } else if (cmd === '/resume') {
    const s = ocListed[parseInt(arg, 10) - 1];
    if (!s) { addMsg('sys', '[ run /sessions first, then /resume N ]'); return; }
    setSession(s.id); terminal.textContent = ''; await loadHistory();
  } else if (cmd === '/stop') {
    if (!ocSession) return;
    await fetch('/api/oc/abort', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({session_id: ocSession}),
    });
    addMsg('sys', '[ stop sent ]');
  } else {
    addMsg('sys', '[ commands: /new /sessions /resume N /stop ]');
  }
}

async function sendMsg() {
  const text = _msgInput.innerText.trim();
  if (!text) return;
  if (streaming && text !== '/stop') return;
  _msgInput.textContent = '';
  renderCaret();
  syncInputH();
  _msgInput.focus();
  if (text.startsWith('/')) { await runCommand(text); return; }
  addMsg('user', text);
  await streamResponse(text);
}

function handleFrame(data, st) {
  if (data.type === 'session') setSession(data.id);
  else if (data.type === 'text') {
    st.text += data.delta;
    st.tw.buffered = st.text;
    st.startTyper();
  }
  else if (data.type === 'tool') terminal.insertBefore(makeSys(toolLine(data)), st.div);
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
    buf += dec.decode(value, {stream: true});
    const lines = buf.split('\n');
    buf = lines.pop();
    for (const line of lines) {
      if (!line.startsWith('data: ')) continue;
      try { handleFrame(JSON.parse(line.slice(6)), st); } catch { /* bad frame */ }
    }
  }
}

async function streamResponse(text) {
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
        terminal.scrollTop = terminal.scrollHeight;
      }, { speed: OC_TYPE_SPEED, onDone: resolve }).start();
    });
  };
  try {
    const r = await fetch('/api/oc/chat', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({text, session_id: ocSession || null}),
    });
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
    div.textContent = '[error: ' + e.message + ']';
  }
  streaming = false;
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
  requestAnimationFrame(() => { terminal.scrollTop = terminal.scrollHeight; });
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
  else await loadHistory();
  if (!terminal.children.length) addMsg('sys', '[ opencode on desktop. /sessions to resume one ]');
  _msgInput.focus();
  renderCaret();
  requestAnimationFrame(() => { syncInputH(); terminal.scrollTop = terminal.scrollHeight; });
})();
