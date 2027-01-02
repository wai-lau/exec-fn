// /yt-dlp: send the link, follow the download at home, offer the file. Every sentence about what
// went wrong comes from the server (api/routes_ytdlp.py), so a guest and the owner read the same.
'use strict';

(function () {
  const $ = (id) => document.getElementById(id);
  const API = '/api/yt-dlp';
  const LOST = "Can't reach the site. Trying again...";
  const KEY = 'yt-job'; // this tab's last job, so that a reload finds it again
  let open = true; // may this visitor start one now
  let busy = false;

  const say = (text) => { $('yt-say').textContent = text; };
  const buttons = () => { $('yt-get').disabled = busy || !open; };

  // {ok, data}: data is the answer, or {message} saying why there is none
  async function call(path, opts) {
    const r = await fetch(API + path, opts);
    const data = await r.json().catch(() => ({}));
    if (r.ok) return { ok: true, data };
    const message = (data.detail && data.detail.message)
      || (r.status === 401 ? 'Your login has ended. Reload the page.'
        : 'Something went wrong. Try again.');
    return { ok: false, data: { message } };
  }

  const post = (path, body) => call(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });

  async function loadState(tell) {
    try {
      const { ok, data } = await call('/state');
      open = ok && data.ok;
      if (tell && data.message && !busy) say(data.message);
      if (data.guests) showGuests(data.guests);
      if ('left' in data) $('yt-note').textContent = `${data.left} left today, up to 20 min each`;
    } catch {
      open = true; // the button still works, and says what is wrong
    }
    buttons();
  }

  // ── the owner's switch for guests ─────────────────────────────────────────
  function showGuests(g) {
    const strip = $('yt-guests');
    if (!strip) return;
    strip.hidden = false;
    $('yt-note').textContent = !g.open && g.refused ? 'youtube refused, guests off'
      : `${g.today} by guests today`;
    for (const b of strip.querySelectorAll('button')) {
      const lit = Boolean(b.dataset.open) === g.open;
      b.classList.toggle('active', lit);
      b.disabled = lit;
    }
  }

  async function switchGuests(e) {
    const b = e.target.closest('button');
    if (!b) return;
    const { ok, data } = await post('/guests', { open: Boolean(b.dataset.open) });
    if (!ok) say(data.message);
    await loadState();
  }

  // ── one download ──────────────────────────────────────────────────────────
  const size = (n) => (n < 1e6 ? `${Math.ceil(n / 1e3)} KB` : `${(n / 1e6).toFixed(1)} MB`);

  function show(job) {
    $('yt-job').hidden = !job.title || job.state === 'failed';
    $('yt-title').textContent = job.title;
    $('yt-bar').value = job.percent;
    const words = {
      waiting: 'Waiting for its turn...',
      reading: 'Reading the video...',
      downloading: `Downloading... ${job.percent}%`,
      ready: `Ready: ${size(job.bytes)}, ${job.ext}. Kept for half an hour.`,
      failed: job.message,
    };
    say(words[job.state]);
    const link = $('yt-save');
    link.hidden = job.state !== 'ready';
    if (!link.hidden) link.href = `${API}/jobs/${job.job}/file`;
  }

  async function follow(id) {
    busy = true;
    buttons();
    for (;;) {
      let answer = null;
      try { answer = await call(`/jobs/${id}`); } catch { say(LOST); }
      if (answer && !answer.ok) {
        end();
        say(answer.data.message);
        break;
      }
      if (answer) {
        show(answer.data);
        if (answer.data.state === 'failed') end();
        if (answer.data.state === 'ready' || answer.data.state === 'failed') break;
      }
      await new Promise((done) => { setTimeout(done, 1000); });
    }
    busy = false;
    await loadState();
  }

  function end() {
    sessionStorage.removeItem(KEY);
    $('yt-job').hidden = true;
    $('yt-save').hidden = true;
  }

  // A file that is gone by now would be saved as an error text, so look before the browser does.
  async function save(e) {
    if (!e.isTrusted) return; // our own click below, after the look
    e.preventDefault();
    const answer = await call(`/jobs/${sessionStorage.getItem(KEY)}`).catch(() => null);
    if (answer && answer.ok) {
      $('yt-save').click();
      return;
    }
    if (answer) end();
    say(answer ? answer.data.message : "Can't reach the site. Try again.");
  }

  async function start(e) {
    e.preventDefault();
    const link = $('yt-link').value.trim();
    if (!link || busy || !open) return;
    busy = true;
    buttons();
    end();
    say('Asking...');
    let answer;
    try { answer = await post('/jobs', { link, form: $('yt-sound').value }); } catch {
      answer = { ok: false, data: { message: "Can't reach the site. Try again." } };
    }
    if (answer.ok) {
      sessionStorage.setItem(KEY, answer.data.job);
      await follow(answer.data.job);
      return;
    }
    busy = false;
    await loadState();
    say(answer.data.message);
  }

  $('yt-form').addEventListener('submit', start);
  $('yt-save').addEventListener('click', save);
  if ($('yt-guests')) $('yt-guests').addEventListener('click', switchGuests);
  loadState(true);
  const last = sessionStorage.getItem(KEY);
  if (last) follow(last);
})();
