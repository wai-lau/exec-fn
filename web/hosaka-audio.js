// Shared client for the home-GPU TTS upstream, proxied same-origin at
// /ws/hosaka. Owns the AudioContext, the iOS unlock dance, the WebSocket, and
// playback of the streamed float32 PCM (24 kHz mono) via scheduled
// AudioBufferSourceNodes. Used by both the /hosaka SPEAK page (tts.js) and the
// /tarot reader narration (tarot-voice.js).
//
// AudioBufferSourceNode scheduling (not an AudioWorklet): on iOS Safari a
// worklet context forced to a non-hardware sampleRate (24 kHz) renders silence
// even when it reports "running". An AudioBuffer carries any rate and gets
// resampled to the hardware rate on playback, so the context is left at its
// default rate and stays audible on iOS.
//
// Player state lives in one mutable `S` object threaded through the helpers
// below (instead of a fat closure) so each stays small; createPlayer() just
// wires S to the public methods.
(function () {
  const SR = 24000; // upstream PCM rate

  // How long the session stays held after the last sound drains. Long enough
  // to bridge a queued Exec utterance or a slow chunk, short enough that her
  // music comes back before she notices it went.
  const RELEASE_MS = 2000;

  // iOS mutes the Web Audio API under the Ring/Silent switch. Looping a silent
  // HTMLMediaElement (in-gesture) moves the page's audio session to "playback",
  // which the switch does NOT mute -- so buffer output is then audible even in
  // silent mode. Looping only WHILE SOMETHING PLAYS: "playback" is also the
  // category that stops every other app's audio, and the first tap anywhere
  // on a nav page unlocks the Exec player, so a loop left running took her
  // music away on every page for as long as the tab lived. release() pauses
  // it; a later play() needs no gesture once the element has played in one.
  function enableSilentModePlayback(S) {
    if (!S.silentEl) {
      S.silentEl = document.createElement("audio");
      S.silentEl.src = "/silence.wav?v=07e3adc4";
      S.silentEl.loop = true;
      S.silentEl.playsInline = true;
      S.silentEl.setAttribute("playsinline", "");
    }
    S.silentEl.play().catch((e) => {
      // Refused for want of a gesture: the earlier unlock no longer counts, so
      // the narrator's next line asks for a tap again (voice-gate.js). Any other
      // failure is an unsupported element -- audio still works with the switch off.
      if (e && e.name === "NotAllowedError") S.unlockedOnce = false;
    });
  }

  // Create + unlock the AudioContext. MUST run synchronously inside a click
  // gesture: iOS Safari only unlocks audio when a buffer source is started (not
  // resume() alone) within the gesture, so the first utterance stays silent
  // otherwise. No forced sampleRate (see file header).
  function unlock(S) {
    if (!S.ctx) {
      S.ctx = new AudioContext();
      S.gainNode = S.ctx.createGain();
      S.gainNode.gain.value = S.volume;
      S.gainNode.connect(S.ctx.destination);
      // Tap for visualizers (e.g. the /hosaka waveform): a parallel branch off
      // the gain node with no onward connection, so it reads the signal without
      // affecting the audible path.
      S.analyser = S.ctx.createAnalyser();
      S.analyser.fftSize = 1024;
      S.gainNode.connect(S.analyser);
    }
    if (S.ctx.state === "suspended") S.ctx.resume();
    enableSilentModePlayback(S); // play through the iOS Ring/Silent switch
    const b = S.ctx.createBuffer(1, 1, S.ctx.sampleRate);
    const s = S.ctx.createBufferSource();
    s.buffer = b;
    s.connect(S.ctx.destination);
    s.start(0);
    S.unlockedOnce = true; // a gesture ran this; the player may now speak
    scheduleRelease(S);    // a bare unlock has nothing to say yet
  }

  // Give the audio session back: pause the silent loop and suspend the
  // context. speak()/speakBuffer() take it again through unlock().
  function release(S) {
    S.releaseTimer = 0;
    if (S.streaming || S.sources.length) return;
    if (S.silentEl) S.silentEl.pause();
    if (S.ctx && S.ctx.state === "running") S.ctx.suspend().catch(() => {});
  }

  function scheduleRelease(S) {
    clearTimeout(S.releaseTimer);
    S.releaseTimer = setTimeout(() => release(S), RELEASE_MS);
  }

  function holdSession(S) {
    clearTimeout(S.releaseTimer);
    S.releaseTimer = 0;
  }

  function flush(S) {
    for (const s of S.sources) {
      try {
        s.stop();
      } catch {
        /* already stopped */
      }
    }
    S.sources = [];
    if (!S.streaming) scheduleRelease(S);
    S.playhead = 0;
    S.startTime = null;
    S.bufferedDur = 0;
  }

  // Schedule one AudioBuffer right after the previous one. Shared by the
  // streamed path (enqueuePCM, one chunk at a time) and the canned-clip path
  // (speakBuffer, one whole utterance) so both keep the same playhead, the same
  // gain node and the same elapsed()/audioDuration() clock.
  function scheduleBuffer(S, buf) {
    holdSession(S);
    if (S.ctx.state === "suspended") S.ctx.resume().catch(() => {});
    const src = S.ctx.createBufferSource();
    src.buffer = buf;
    src.connect(S.gainNode);
    const at = Math.max(S.ctx.currentTime + 0.05, S.playhead);
    src.start(at);
    if (S.startTime === null) {
      S.startTime = at;
      if (S.cur && S.cur.onFirstAudio) S.cur.onFirstAudio(at);
    }
    S.playhead = at + buf.duration;
    S.bufferedDur += buf.duration;
    if (S.cur && S.cur.onSchedule) S.cur.onSchedule(at, buf.duration);
    S.sources.push(src);
    src.onended = () => {
      S.sources = S.sources.filter((x) => x !== src);
      if (!S.sources.length && !S.streaming) scheduleRelease(S);
    };
    if (S.cur && S.cur.onChunk) S.cur.onChunk(S.bufferedDur);
  }

  // Schedule one PCM chunk (Float32Array @ 24 kHz) from the stream.
  function enqueuePCM(S, f32) {
    if (!f32.length) return;
    const buf = S.ctx.createBuffer(1, f32.length, SR);
    buf.getChannelData(0).set(f32);
    scheduleBuffer(S, buf);
  }

  // The utterance's terminal frame arrived: nothing more is coming, so the
  // session may go once what is buffered has played out.
  function endStream(S) {
    S.streaming = false;
    if (!S.sources.length) scheduleRelease(S);
  }

  // Concurrent speak() calls (fire-and-forget callers like exec-voice.js carry
  // no busy-guard) can both see S.ws not-yet-OPEN and both call this. Cache the
  // in-flight connect on S so a second caller awaits the SAME socket instead of
  // opening another one and overwriting S.ws mid-handshake -- which would abandon
  // the first socket, still accepted server-side, open forever.
  function openSocket(S) {
    if (S._connecting) return S._connecting;
    const p = new Promise((resolve, reject) => {
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      S.ws = new WebSocket(`${scheme}://${location.host}/ws/hosaka`);
      const sock = S.ws; // this handler's own socket, for the onclose guard below
      S.ws.binaryType = "arraybuffer";
      S.ws.onopen = () => {
        if (S.opts.onConnState) S.opts.onConnState("connected");
        resolve();
      };
      S.ws.onerror = () => {
        if (S.opts.onConnState) S.opts.onConnState("error");
        reject(new Error("ws error"));
      };
      S.ws.onclose = () => {
        if (S.opts.onConnState) S.opts.onConnState("disconnected");
        // The socket died with an utterance still in flight (dropped network,
        // proxy restart) — no {end}/{error} is coming. Consumers pace off the
        // audio clock and wait on that terminal frame, so deliver a synthetic
        // one rather than leaving them waiting forever. Only for the LIVE socket:
        // a superseded one closing late must not fail the utterance that already
        // moved to its replacement.
        if (S.ws !== sock) return;
        endStream(S);
        const cur = S.cur;
        S.cur = null;
        if (cur && cur.onStatus) cur.onStatus({ type: "error", detail: "voice connection lost" });
      };
      S.ws.onmessage = (e) => {
        if (typeof e.data === "string") {
          let msg;
          try {
            msg = JSON.parse(e.data);
          } catch {
            return;
          }
          if (msg.type === "end" || msg.type === "error") endStream(S);
          if (S.cur && S.cur.onStatus) S.cur.onStatus(msg);
          return;
        }
        enqueuePCM(S, new Float32Array(e.data));
      };
    });
    S._connecting = p.finally(() => {
      S._connecting = null;
    });
    return S._connecting;
  }

  // Speak one utterance. Opens the socket on first use, drops any previous tail,
  // then streams. Callbacks fire per-utterance:
  //   onStatus(msg)      -- {type:"start"|"end"|"error", detail?}
  //   onFirstAudio(at)   -- first PCM chunk scheduled (ctx clock)
  //   onChunk(seconds)   -- running buffered duration after each chunk
  //   onSchedule(at, d)  -- each chunk's start on the ctx clock, and its length
  //
  // `req.append` keeps what is already playing and schedules this utterance
  // straight after it, on the same clock: the next sentence of a reply that is
  // still being written (voice-narrator.js series). Send it only after the
  // previous utterance's {end} -- the proxy cuts an upstream that is still
  // generating when a new request arrives (routes_tts._ws_dispatch).
  async function speak(S, req) {
    S.streaming = true;    // before unlock(), so its release timer stands down
    unlock(S);
    holdSession(S);
    if (S.ctx.state === "suspended") await S.ctx.resume();
    try {
      if (!S.ws || S.ws.readyState !== WebSocket.OPEN) await openSocket(S);
    } catch (e) {
      endStream(S);
      throw e;
    }
    if (!req.append) flush(S);
    S.cur = { onStatus: req.onStatus, onFirstAudio: req.onFirstAudio, onChunk: req.onChunk,
              onSchedule: req.onSchedule };
    S.ws.send(
      JSON.stringify({
        input: req.input,
        backend: req.backend,
        voice: req.voice,
        params: req.params || {},
      }),
    );
  }

  // Play an ALREADY-RENDERED clip (the pre-generated /tarot opening) instead of
  // synthesizing one. No socket is opened -- there is nothing to synthesize --
  // but everything downstream is the same path a streamed utterance takes: the
  // iOS unlock, the silent-switch session, the gain node the mute button owns,
  // and the playhead the typewriter paces off. {end} fires as soon as it is
  // scheduled, because a file is fully buffered by definition.
  async function speakBuffer(S, req) {
    unlock(S);
    holdSession(S);
    if (S.ctx.state === "suspended") await S.ctx.resume();
    flush(S);
    S.cur = { onStatus: req.onStatus };
    let buf;
    try {
      // decodeAudioData DETACHES the ArrayBuffer it is given; decode a copy so
      // the caller's clip survives for a replay.
      buf = await S.ctx.decodeAudioData(req.data.slice(0));
    } catch {
      if (S.cur && S.cur.onStatus) S.cur.onStatus({ type: "error", detail: "clip decode failed" });
      return;
    }
    scheduleBuffer(S, buf);
    if (S.cur && S.cur.onStatus) S.cur.onStatus({ type: "end" });
  }

  function createPlayer(opts = {}) {
    const S = {
      ctx: null, gainNode: null, analyser: null, ws: null, _connecting: null,
      volume: opts.volume == null ? 1.0 : opts.volume,
      playhead: 0,      // next free time on the schedule (ctx clock)
      sources: [],      // scheduled buffer sources, for flush()
      silentEl: null,
      streaming: false, // an utterance's terminal frame is still to come
      releaseTimer: 0,  // pending release() of the audio session
      unlockedOnce: false, // a user-gesture unlock has run at least once
      cur: null,        // current utterance {onStatus, onFirstAudio, onChunk}
      startTime: null,  // ctx clock time the current utterance begins
      bufferedDur: 0,   // seconds scheduled for the current utterance
      opts,
    };
    return {
      unlock: () => unlock(S),
      speak: (req) => speak(S, req),
      speakBuffer: (req) => speakBuffer(S, req),
      flush: () => flush(S),
      setVolume(v) {
        S.volume = v;
        if (S.gainNode) S.gainNode.gain.value = v;
      },
      // the audio clock (seconds), the one onSchedule's `at` is on
      now() {
        return S.ctx ? S.ctx.currentTime : 0;
      },
      // seconds of the current utterance that have actually played
      elapsed() {
        if (S.startTime === null || !S.ctx) return 0;
        return Math.max(0, S.ctx.currentTime - S.startTime);
      },
      // seconds of audio buffered so far (final once {end} arrives)
      audioDuration() {
        return S.bufferedDur;
      },
      // Live state: is the context running RIGHT NOW. Racy -- on Windows Chrome
      // (WASAPI) the state can read non-running between a gesture-unlock and the
      // next playback even though audio is fully usable. Prefer gestureUnlocked()
      // to decide "may we speak"; speak() itself resumes a suspended context.
      isUnlocked() {
        return !!S.ctx && S.ctx.state === "running";
      },
      // Sticky: has a user gesture ever unlocked this player. The correct gate
      // for "audio is permitted" -- doesn't false-negative on a transient suspend.
      gestureUnlocked() {
        return S.unlockedOnce;
      },
      // AnalyserNode tapping the output, or null before the first unlock().
      getAnalyser() {
        return S.analyser;
      },
    };
  }

  window.HosakaAudio = { createPlayer };
})();
