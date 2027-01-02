// TTS page client: drives the SPEAK UI (voice list, knobs) and plays streamed
// audio via the shared HosakaAudio player (see hosaka-audio.js for the WS +
// iOS-unlock + PCM-scheduling core). Auth is the app's session cookie -- sent
// automatically on the same-origin WS handshake.
const $ = (id) => document.getElementById(id);
// #tts-status carries only diagnostic detail now (offline reason / error text);
// the speak lifecycle (ready -> generating -> speaking) drives the SPEAK button.
const setStatus = (s) => {
  $("tts-status").textContent = s;
};
const setBtn = (label, enabled) => {
  const b = $("tts-speak");
  b.textContent = label;
  b.disabled = !enabled;
};

// The upstream lives on a home GPU box behind an SSH tunnel; when its model
// server is down the WS just closes ("disconnected" from the raw conn state),
// which reads like a bug. Name the real cause instead.
const OFFLINE = "TTS server offline — start it on Wai's GPU";

const PARAM_IDS = ["exaggeration", "cfg_weight", "temperature", "speed"];

// Fallback for upstreams that don't tag voices with `cb`: backends whose
// generation runs through Chatterbox, so the clone knobs
// (exaggeration/cfg_weight/temperature) take effect. `rvc` = a Chatterbox
// clone fed through RVC voice conversion (e.g. charlie) -- still Chatterbox
// underneath. kokoro/piper honor only speed. When the upstream sends `cb` per
// voice (authoritative), that wins -- see reflectBackend().
const CLONE_BACKENDS = new Set(["chatterbox", "rvc"]);

// The page opens on the full Charlie, and never by itself on a fast voice (owner, 2027-01-02: the
// fast Charlie sounds bad).
const DEFAULT_VOICE = "charlie";
const isFast = (o) => o.value.endsWith("_fast");

// Per-voice loudness trim so every voice's default lands at ~80% of the clipping limit (output
// peak ~0.8) at volume knob 1.0. Effective gain = volume knob * this trim, so gain = 0.8 /
// (voice's measured worst-case peak): nicole peaks ~0.59 (kokoro, quiet) -> 1.35; glados ~1.01
// (piper, hot) -> 0.79; charlie ~0.83 (rvc clone) -> 0.97; the other piper voices 1.0, as
// glados; clank_cb 0.87. Unknown voices fall back to 1.0.
const VOICE_GAIN = {
  nicole: 1.35, glados: 0.79, charlie: 0.97, clank_cb: 0.92,
  charlie_fast: 0.79, clank_fast: 0.79,
};
const voiceGain = () => VOICE_GAIN[$("tts-voice").value] ?? 1.0;

// Charlie (RVC clone) degrades past 1.1x playback speed; cap its slider there.
// Other voices keep the full range.
const SPEED_CAP = { charlie: 1.1 };
const applyVolume = () => player.setVolume(parseFloat($("tts-volume").value) * voiceGain());

// The clone sliders follow the voice: what was last set by hand for it, else its own defaults from
// the voice list (`cb_params`), else the page's. A hand-set value is kept in this browser with the
// default it replaced, and is dropped when that default changes.
const CLONE_IDS = ["exaggeration", "cfg_weight", "temperature"];
const KNOBS_KEY = "hosaka-knobs";
let knobsVoice = null; // whose values the sliders show

function savedKnobs() {
  try {
    return JSON.parse(localStorage.getItem(KNOBS_KEY)) || {};
  } catch {
    return {};
  }
}

function voiceDefault(name) {
  const own = JSON.parse($("tts-voice").selectedOptions[0]?.dataset.params || "{}")[name];
  return Number.isFinite(own) ? own : parseFloat($("tts-" + name).defaultValue);
}

function applyVoiceKnobs() {
  const voice = $("tts-voice").value;
  if (voice === knobsVoice || !selectedIsClone()) return;
  knobsVoice = voice;
  const saved = savedKnobs()[voice] || {};
  for (const name of CLONE_IDS) {
    const el = $("tts-" + name);
    const def = voiceDefault(name);
    el.value = saved[name]?.def === def ? saved[name].value : def;
    $("tts-" + name + "-val").textContent = parseFloat(el.value).toFixed(2);
  }
}

function keepKnob(name) {
  const voice = $("tts-voice").value;
  const all = savedKnobs();
  const value = parseFloat($("tts-" + name).value);
  all[voice] = { ...all[voice], [name]: { value, def: voiceDefault(name) } };
  try {
    localStorage.setItem(KNOBS_KEY, JSON.stringify(all));
  } catch {
    // storage off or full: the sliders still work, they are only not remembered
  }
}

let speaking = false; // suppress health polling clobbering live speak status
let health = { ok: false, home: false, piper: false };

// The params are locked in for the in-flight utterance, so freeze every knob
// for the whole generating->playback lifecycle. The `.busy` class dims + makes
// all knob blocks non-interactive uniformly; don't also set the speed slider's
// `disabled` (the native UA grey made it look different from the others).
const setSpeaking = (on) => {
  speaking = on;
  document.querySelector(".tts").classList.toggle("busy", on);
};

const player = HosakaAudio.createPlayer({
  onConnState: (state) => {
    if (state === "error" || state === "disconnected") {
      if (speaking) { setSpeaking(false); setBtn("Speak", true); }
      setStatus(OFFLINE);
    }
  },
});

// Minimalist playback scope: a scrolling waveform pinned to the right edge.
// Always present -- on load it shows a flat baseline; each animation frame
// samples the player's analyser tap for a single peak amplitude and pushes it
// onto the right edge, scrolling older samples left. When nothing is playing the
// analyser reads silence (or is absent before the first unlock), so the trace
// sits flat. The stroke hue is read from the canvas `color` (set in tts.css) so
// the palette stays in CSS.
const wave = (() => {
  const cv = $("tts-wave");
  const cx = cv && cv.getContext("2d");
  if (!cx) return { start() {} };
  let timer = 0;
  let cols = [];
  let stroke = "currentColor";

  const dpr = () => window.devicePixelRatio || 1;
  function resize() {
    const r = cv.getBoundingClientRect();
    cv.width = Math.max(1, Math.round(r.width * dpr()));
    cv.height = Math.max(1, Math.round(r.height * dpr()));
    stroke = getComputedStyle(cv).color || stroke;
  }

  function peak() {
    const an = player.getAnalyser();
    if (!an) return 0;
    const buf = new Uint8Array(an.fftSize);
    an.getByteTimeDomainData(buf);
    let m = 0;
    for (let i = 0; i < buf.length; i++) {
      const v = Math.abs(buf[i] - 128) / 128;
      if (v > m) m = v;
    }
    return m;
  }

  function frame() {
    const w = cv.width, h = cv.height, mid = h / 2;
    cols.push(peak()); // silence (or 0 before unlock) keeps the line flat
    while (cols.length > w) cols.shift(); // scroll left
    cx.clearRect(0, 0, w, h);
    cx.strokeStyle = stroke;
    cx.lineWidth = dpr();
    cx.beginPath();
    const base = w - cols.length; // newest sample hugs the right edge
    for (let i = 0; i < cols.length; i++) {
      const x = base + i + 0.5;
      const a = cols[i] * (mid - 1);
      cx.moveTo(x, mid - a);
      cx.lineTo(x, mid + a);
    }
    cx.stroke();
  }

  return {
    // Timer-driven, not requestAnimationFrame: WebKit throttles rAF to a crawl
    // when the window loses focus, freezing the scope while audio still plays.
    // setInterval keeps firing at full rate for a visible-but-unfocused window
    // (it only clamps once the tab is fully hidden, where the wave isn't seen).
    start() {
      if (timer) return;
      resize();
      timer = setInterval(frame, 1000 / 60);
    },
  };
})();

// Only glados lives on the droplet; every other voice needs the home box (`home` in the list).
function voiceLive(option) {
  return option.dataset.home === "0" ? health.piper : health.home;
}

function applyHealth() {
  const sel = $("tts-voice");
  for (const o of sel.options) {
    o.disabled = !voiceLive(o);
  }
  // If the selected voice's upstream just went down, move to a live one.
  const cur = sel.selectedOptions[0];
  if (cur && cur.disabled) {
    const up = [...sel.options].filter((o) => !o.disabled);
    const live = up.find((o) => !isFast(o)) || up[0];
    if (live) live.selected = true;
  }
  const liveSel = sel.selectedOptions[0];
  if (liveSel && voiceLive(liveSel)) {
    setBtn("Speak", true);
    setStatus(health.home ? "" : "Wai's GPU offline -- glados only");
  } else {
    setBtn("offline", false);
    setStatus(OFFLINE);
  }
  if (typeof reflectBackend === "function") reflectBackend();
}

// Poll the upstream so the page shows offline BEFORE the user hits SPEAK (a bound
// tunnel port isn't liveness -- see /api/hosaka/health).
async function checkHealth() {
  if (speaking) return; // mid-speak: the button shows generating/speaking
  try {
    health = await (await fetch("/api/hosaka/health")).json();
  } catch {
    health = { ok: false, home: false, piper: false };
  }
  // Loaded while the home box was away: its voices are not in the list yet.
  if (listed && health.home && !$("tts-voice").querySelector('[data-home="1"]')) await loadVoices();
  applyHealth();
}

let listed = false; // the first answer is in

async function loadVoices() {
  const sel = $("tts-voice");
  let voices;
  try {
    voices = await (await fetch("/api/hosaka/voices")).json();
  } catch {
    voices = [];
  }
  listed = true;
  if (!voices.length) {
    sel.innerHTML = '<option value="nicole">nicole</option>';
    return;
  }
  sel.innerHTML = "";
  const label = (v) => v.name || v.id;
  for (const v of voices.sort((a, b) => label(a).localeCompare(label(b)))) {
    const o = document.createElement("option");
    o.value = v.id;
    o.textContent = label(v);
    o.dataset.backend = v.backend;
    o.dataset.home = v.home === false ? "0" : "1";
    // Authoritative chatterbox-clone flag from the upstream, when present.
    if (v.cb != null) o.dataset.cb = v.cb ? "1" : "0";
    // Charlie (rvc) keeps the page's own values: her `cb_params` are for callers that send none.
    if (v.cb_params && v.backend === "chatterbox") o.dataset.params = JSON.stringify(v.cb_params);
    sel.appendChild(o);
  }
  const all = [...sel.options];
  const def = all.find((o) => o.value === DEFAULT_VOICE) || all.find((o) => !isFast(o));
  if (def) def.selected = true;
  reflectBackend();
  applyHealth();
}

function selectedBackend() {
  const o = $("tts-voice").selectedOptions[0];
  return o ? o.dataset.backend : "kokoro";
}

// Does the selected voice run through Chatterbox (clone knobs apply). Prefer the
// upstream's per-voice `cb` flag; fall back to the backend heuristic when absent.
function selectedIsClone() {
  const o = $("tts-voice").selectedOptions[0];
  if (o && o.dataset.cb != null) return o.dataset.cb === "1";
  return CLONE_BACKENDS.has(selectedBackend());
}

// Dim the clone knobs for non-Chatterbox voices (kokoro/piper honor only speed).
function reflectBackend() {
  $("tts-cb").classList.toggle("off", !selectedIsClone());
  applyVoiceKnobs();
  applyVolume(); // re-trim for the newly selected voice
  applySpeedCap(); // charlie degrades past 1.1x
}

function applySpeedCap() {
  const el = $("tts-speed");
  const cap = SPEED_CAP[$("tts-voice").value] ?? 2;
  el.max = cap;
  if (parseFloat(el.value) > cap) {
    el.value = cap;
    $("tts-speed-val").textContent = parseFloat(el.value).toFixed(2);
  }
}

function wireKnobs() {
  for (const name of [...PARAM_IDS, "volume"]) {
    const el = $("tts-" + name);
    const out = $("tts-" + name + "-val");
    const show = () => {
      out.textContent = parseFloat(el.value).toFixed(2);
    };
    el.addEventListener("input", () => {
      show();
      if (name === "volume") applyVolume();
      if (CLONE_IDS.includes(name)) keepKnob(name);
    });
    show();
  }
}

function params() {
  const p = {};
  for (const name of PARAM_IDS) p[name] = parseFloat($("tts-" + name).value);
  return p;
}

async function speak() {
  setSpeaking(true);
  setStatus("");
  setBtn("generating...", false);
  await player.speak({
    input: $("tts-text").value,
    backend: selectedBackend(),
    voice: $("tts-voice").value,
    params: params(),
    onStatus: (msg) => {
      if (msg.type === "error") {
        setSpeaking(false);
        setBtn("Speak", true);
        setStatus(msg.detail === "tts upstream unreachable" ? OFFLINE : "error: " + msg.detail);
      } else if (msg.type === "start") {
        setBtn("generating...", false);
      } else if (msg.type === "end") {
        // {end} = upstream done sending; audio is buffered + playing. Hold the
        // button on "speaking..." for the remaining playback, then free it.
        setBtn("speaking...", false);
        const remainMs = Math.max(0, player.audioDuration() - player.elapsed()) * 1000;
        setTimeout(() => {
          setSpeaking(false);
          setBtn("Speak", true);
        }, remainMs + 200);
      }
    },
  });
}

// Live count of OTHER people on the hosaka voice backend right now -- this
// page's own socket is excluded, and /tarot readers are included (they hold the
// same presence socket). Socket + backoff live in hosaka-presence.js.
function mountPresence() {
  const el = $("tts-presence");
  // The count is cosmetic, so a missing module must never throw here: an
  // exception in this handler would skip everything after it, and checkHealth()
  // used to be after it -- leaving `health` at its false default, which greys
  // out every voice and shows the page as offline while the box is up.
  if (!el || typeof HosakaPresence === "undefined") return;
  HosakaPresence.mount((n) => {
    el.textContent = n === 1 ? "1 other person speaking" : n + " other people speaking";
  });
}

window.addEventListener("DOMContentLoaded", () => {
  wireKnobs();
  applyVolume();
  $("tts-voice").addEventListener("change", applyHealth);
  loadVoices();
  wave.start(); // always-on scope -- flat baseline until audio plays
  checkHealth(); // before the cosmetics -- Speak must never wait on them
  mountPresence();
  // Each slider's (i) shows/hides that slider's own description.
  for (const info of document.querySelectorAll(".tts-info")) {
    info.addEventListener("click", (e) => {
      e.preventDefault(); // inside a <label>: never let it reach the slider
      const on = info.closest(".tts-knob").classList.toggle("show-desc");
      info.setAttribute("aria-expanded", String(on));
    });
  }
  setInterval(checkHealth, 15000);
  $("tts-speak").addEventListener("click", () => {
    player.unlock(); // synchronous, in-gesture -- the iOS audio unlock
    speak().catch((err) => {
      setSpeaking(false);
      setBtn("Speak", true);
      setStatus("error: " + err.message);
    });
  });
});

// GPU mode control extracted to the shared web/gpu-mode.js (loaded by both
// /hosaka and /emet); tts.html includes it after this file.
