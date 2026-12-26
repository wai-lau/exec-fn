(function () {
  'use strict';
  if (window.location.pathname === '/exec') return;

  // ── state ─────────────────────────────────────────────────────────────────
  let isOpen = false;
  let monitorTotal = 0;          // monitor notifications known this session

  // ── DOM refs ──────────────────────────────────────────────────────────────
  // The transcript itself -- rendering, the stream, commands, history -- is the
  // exec-term.js family's (shared global scope). This file is the shell: the
  // bubble, the panel, the unread badge, the composer and the monitor feed.
  let bubble, badge, panel, termEl, msgInput, preEl, postEl;

  // ── boot ──────────────────────────────────────────────────────────────────
  function init() {
    loadMarked(function () {
      marked.use({ breaks: true });
      // Build the panel ONLY after its stylesheet has applied. Otherwise the
      // panel paints unstyled (static, visible at top of body) for a frame, then
      // the late CSS snaps in `transform: translateY(-100%)` *with* transition —
      // so it visibly slides offscreen on every load. Gating on link.onload
      // means the element's first paint is already the hidden state: no animation.
      loadStyles(function () {
        buildBubble();
        buildPanel();
        // The status bar goes at the bottom, under the input bar.
        execStatusMount(panel);
        wireInput();
        if (window.execMicInit) execMicInit(micHost());
        execRestorePosition(bubble);
        // SSE connects only after history resolves, so a comment landing mid-fetch can't double-render.
        loadHistory().then(function () { handleExecParam(); connectMonitorStream(); });
      });
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  // ── styles ────────────────────────────────────────────────────────────────
  // ── bubble ────────────────────────────────────────────────────────────────
  function buildBubble() {
    bubble = document.createElement('div');
    bubble.id = 'exec-bubble';
    bubble.innerHTML = '<img src="/guru-pink.png" alt="exec"><span id="exec-badge"></span>';
    document.body.appendChild(bubble);
    badge = document.getElementById('exec-badge');
    execMakeDraggable(bubble, togglePanel);
  }

  // ── panel ─────────────────────────────────────────────────────────────────
  function buildPanel() {
    panel = document.createElement('div');
    panel.id = 'exec-panel';
    panel.innerHTML =
      '<div id="exec-term"></div>' +
      '<div id="exec-input-area">' +
        '<div id="exec-iline">' +
          '<span id="exec-prompt">$</span>' +
          '<div id="exec-iwrap">' +
            '<div id="exec-idisp"><span id="exec-ipre"></span><span id="exec-icursor"></span><span id="exec-ipost"></span></div>' +
            '<div id="exec-minput" contenteditable="true" enterkeyhint="enter" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false"></div>' +
          '</div>' +
          '<button id="exec-ph-close">[x]</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(panel);
    termEl = document.getElementById('exec-term');
    execTermEl = termEl;
    execZoomBind(termEl);
    msgInput = document.getElementById('exec-minput');
    preEl = document.getElementById('exec-ipre');
    postEl = document.getElementById('exec-ipost');
    document.getElementById('exec-ph-close').addEventListener('click', closePanel);
    // The voice toggle is the shared control (voice-ui.js) — same element and
    // same data-on contract as /tarot's and /cc's; only the placement is ours.
    if (window.execVoice) {
      const line = document.getElementById('exec-iline');
      line.insertBefore(execVoice.button({ id: 'exec-mute' }),
                        document.getElementById('exec-ph-close'));
    }
    // Click-outside-to-close, decided in the CAPTURE phase -- a control that
    // removes itself on tap (exec-choices' answer buttons) leaves a DETACHED
    // target, which a bubble-phase containment test reads as 'outside'.
    // Why it has to be capture: ARCHITECTURE.md §12.
    let fromInside = false;
    function markOrigin(e) {
      // The "tap to hear" overlay sits over the panel, not in it, and a tap
      // there is an answer to Exec, not a dismissal (voice-gate.js).
      fromInside = panel.contains(e.target) || bubble.contains(e.target) ||
        !!(e.target.closest && e.target.closest('#voice-gate'));
    }
    function closeIfOutside() {
      if (!isOpen) return;
      if (!fromInside) closePanel();
    }
    document.addEventListener('click', markOrigin, true);
    document.addEventListener('touchend', markOrigin, true);
    document.addEventListener('click', closeIfOutside);
    document.addEventListener('touchend', closeIfOutside);
  }

  // ── open / close ──────────────────────────────────────────────────────────
  function togglePanel() { isOpen ? closePanel() : openPanel(); }

  function openPanel() {
    isOpen = true;
    panel.classList.add('open');
    markRead();
    if (msgInput) msgInput.focus();
    setTimeout(function () { if (msgInput) msgInput.focus(); }, 240);
    fetch('/api/monitor/flush', { method: 'POST' }).catch(function () {});
    // A message is likely: start the agent (claude-box/warm.mjs).
    fetch('/api/cc/warm', { method: 'POST' }).catch(function () {});
  }

  // Closing ends any voice session: a mic left open behind a hidden panel is
  // one that keeps sending messages with nothing on screen to show for it.
  function closePanel() {
    isOpen = false;
    panel.classList.remove('open');
    if (window.execMicStop) execMicStop();
  }

  // Open the bubble with the input prefilled (e.g. the card dialog's chat button).
  // Deferred a tick so the originating click finishes bubbling first — otherwise
  // the document click-outside handler sees isOpen and closes it immediately.
  window.openExecChat = function (prefill) {
    setTimeout(function () {
      openPanel();
      if (prefill != null && msgInput) {
        msgInput.textContent = prefill;
        var range = document.createRange();
        range.selectNodeContents(msgInput);
        range.collapse(false);
        var sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        msgInput.focus();
        renderCaret();
      }
    }, 0);
  };

  // iOS raises the soft keyboard only for a focus() that runs synchronously
  // inside a user gesture — never on load or from a setTimeout. When exec=open
  // opens the panel without a gesture, seat focus on the first interaction so
  // the input is typable and the keyboard comes up.
  function armFirstGestureFocus() {
    var onFirst = function (e) {
      // Taps on a real control manage their own focus — let them through.
      // `.mic` is the `$` prompt, a SPAN: without it the preventDefault below
      // eats the first tap on the mic and it only opens on the second.
      if (e.target.closest('button, a, input, textarea, [contenteditable], .mic')) {
        document.removeEventListener('pointerdown', onFirst, true);
        return;
      }
      // Empty-space tap: completing it on a non-editable element would blur the
      // input we just focused and iOS drops the keyboard — preventDefault stops
      // the focus steal.
      e.preventDefault();
      document.removeEventListener('pointerdown', onFirst, true);
      if (!isOpen || !msgInput) return;
      msgInput.focus({ preventScroll: true });
      if (document.activeElement === msgInput) {
        var range = document.createRange();
        range.selectNodeContents(msgInput);
        range.collapse(false);
        var sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        renderCaret();
      }
    };
    document.addEventListener('pointerdown', onFirst, { capture: true, passive: false });
  }

  // ── ?exec=open — open expanded on load, answer a queued shortcut message ─────
  function handleExecParam() {
    var params;
    try { params = new URLSearchParams(window.location.search); } catch (_) { return; }
    if (params.get('exec') !== 'open') return;
    openPanel();
    armFirstGestureFocus();
  }

  // ── unread badge ──────────────────────────────────────────────────────────
  var READ_KEY = 'exec_last_read_count';
  function setUnread(n) {
    badge.textContent = n;
    badge.style.display = n > 0 ? 'flex' : 'none';
  }
  // Badge = monitor notifications since last read. The read marker is the monitor
  // count at last open, kept in localStorage so it survives reloads. chat.json
  // clears each morning, so a total below the marker means a reset -> all unread.
  function recomputeUnread() {
    var lr = parseInt(localStorage.getItem(READ_KEY), 10) || 0;
    if (monitorTotal < lr) { lr = 0; localStorage.setItem(READ_KEY, '0'); }
    setUnread(Math.max(0, monitorTotal - lr));
  }
  function markRead() {
    localStorage.setItem(READ_KEY, String(monitorTotal));
    setUnread(0);
  }

  // ── message rendering ─────────────────────────────────────────────────────
  // execAddMsg (exec-term.js) is the one renderer; the monitor feed below and
  // exec-choices' sys lines use it like everything else.
  const addMsg = (role, text, cardId) => execAddMsg(role, text, { cardId: cardId });

  // ── input ─────────────────────────────────────────────────────────────────
  // The caret mirror is shared (chat-dom.js). This copy was the one that never
  // grew the try/catch the other three did -- a stale selection after a send
  // throws IndexSizeError on WebKit, which is Wai's phone.
  let caret = null;
  function renderCaret() {
    if (!caret) caret = chatCaret(msgInput, preEl, postEl);
    caret.render();
  }

  function wireInput() {
    // A newline grows the composer and shrinks the transcript: keep its last
    // line in view instead of letting the new row cover it.
    msgInput.addEventListener('input', function () {
      renderCaret();
      termEl.scrollTop = termEl.scrollHeight;
    });
    msgInput.addEventListener('keyup', renderCaret);
    msgInput.addEventListener('click', renderCaret);
    document.addEventListener('selectionchange', function () {
      if (document.activeElement === msgInput) renderCaret();
    });
    msgInput.addEventListener('blur', function () {
      document.getElementById('exec-icursor').style.display = 'none';
    });
    msgInput.addEventListener('focus', function () {
      document.getElementById('exec-icursor').style.display = 'inline-block';
      renderCaret();
    });
    // With a mouse (desktop), Enter sends and Shift+Enter is a newline.
    // On touch, Enter is a newline (the browser's own); the THIRD Enter in a row sends,
    // the two blank lines it leaves trimmed off. Counted on beforeinput, not
    // keydown, so a phone keyboard's return (key 'Unidentified' on Android)
    // counts too. Any other edit resets the run. Ctrl/Cmd+Enter sends at once.
    let enterRun = 0;
    msgInput.addEventListener('beforeinput', function (e) {
      if (e.inputType !== 'insertParagraph' && e.inputType !== 'insertLineBreak') { enterRun = 0; return; }
      if (++enterRun < 3) return;
      e.preventDefault();
      enterRun = 0;
      sendMsg();
    });
    msgInput.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter') return;
      const desktop = !e.shiftKey && matchMedia('(hover: hover) and (pointer: fine)').matches;
      if (desktop || e.ctrlKey || e.metaKey) { e.preventDefault(); enterRun = 0; sendMsg(); }
    });
    msgInput.addEventListener('paste', onPaste);
    wireDrop();
  }

  // Drag files anywhere onto the page: the panel opens and they wait above the
  // composer. Bound on WINDOW, because a file dropped outside a drop target
  // makes the browser navigate to it -- leaving /rd for a PDF viewer.
  function wireDrop() {
    const hasFiles = function (e) {
      return e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], 'Files') !== -1;
    };
    window.addEventListener('dragover', function (e) {
      if (!hasFiles(e)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'copy';
      panel.classList.add('drag-over');
    });
    window.addEventListener('dragleave', function (e) {
      if (!e.relatedTarget) panel.classList.remove('drag-over');
    });
    window.addEventListener('drop', function (e) {
      if (!hasFiles(e)) return;
      e.preventDefault();
      panel.classList.remove('drag-over');
      if (!isOpen) openPanel();
      execAttach(e.dataTransfer.files);
    });
  }

  // A pasted FILE (a screenshot, a copied PDF) is queued above the composer
  // (exec-attach.js). Anything else is pasted as PLAIN text -- rich HTML drags
  // in inline colours invisible on the dark panel.
  function onPaste(e) {
    const cd = e.clipboardData || window.clipboardData;
    e.preventDefault();
    if (cd.files && cd.files.length) { execAttach(cd.files); return; }
    document.execCommand('insertText', false, cd.getData('text/plain'));
    renderCaret();
  }

  // Sending while a turn runs is allowed: it interrupts it (exec-interrupt.js).
  function sendMsg() {
    const text = msgInput.innerText.trim();
    if (!text && !execPending.length) return;
    msgInput.textContent = '';
    renderCaret();
    msgInput.focus();
    execSendText(text);
  }

  // The panel mic (exec-mic.js, engine in voice-input.js) drives the composer
  // from outside this closure: it needs the send path a typed message takes,
  // and the two states whose audio must never become the next message — a reply
  // still streaming, and Exec's GLaDOS voice playing that reply out loud.
  function micHost() {
    return {
      prompt: document.getElementById('exec-prompt'),
      send: sendMsg,
      fill: function (t) { msgInput.textContent = t; renderCaret(); },
      blur: function () { if (document.activeElement === msgInput) msgInput.blur(); },
      busy: function () { return execStreaming || !!(window.execVoice && execVoice.isSpeaking()); },
    };
  }

  // ── history ───────────────────────────────────────────────────────────────
  // Replay lives in exec-term.js (the sidecar is checked first, so a logged-out
  // or offline agent says so); the panel keeps the unread count it hands back.
  async function loadHistory() {
    await execAnnounceState();
    const res = await execLoadHistory();
    if (!res) return;
    monitorTotal = res.monitorTotal;
    if (isOpen) markRead(); else recomputeUnread();
    execFollowRun();   // reopened mid-answer: the rest lands when it ends
  }

  // ── monitor stream ───────────────────────────────────────────────────────
  var monitorThinkEl = null;
  function setMonitorThinking(on) {
    if (on && !monitorThinkEl) {
      monitorThinkEl = document.createElement('div');
      monitorThinkEl.className = 'msg probe';
      monitorThinkEl.innerHTML = '<div class="msg-body"><span id="exec-bc"><span></span><span></span><span></span></span></div>';
      termEl.appendChild(monitorThinkEl);
      termEl.scrollTop = termEl.scrollHeight;
    } else if (!on && monitorThinkEl) {
      monitorThinkEl.remove();
      monitorThinkEl = null;
    }
  }

  var monitorConnected = false;

  function connectMonitorStream() {
    var src = new EventSource('/api/monitor/stream');
    // A dropped stream (backgrounded tab, phone asleep, network flap) eats
    // every push it missed -- EventSource never replays. So on a RECONNECT,
    // nudge any open board to refetch; without this a gap shorter than the
    // 30s wake threshold left /hq and /rd sitting on a stale board.
    src.onopen = function () {
      if (monitorConnected) window.dispatchEvent(new Event('exec:cards-changed'));
      monitorConnected = true;
    };
    src.onmessage = function (e) {
      try {
        var data = JSON.parse(e.data);
        if (data.thinking !== undefined) {
          setMonitorThinking(data.thinking);
        } else if (data.cards_changed) {  // serverside mutation -> open board reloads live
          window.dispatchEvent(new Event('exec:cards-changed'));
        } else if (data.comment) {
          setMonitorThinking(false);
          addMsg('probe', data.comment, data.card_id);
          if (window.execVoice) execVoice.speak(data.comment);  // narrate nudge / monitor
          monitorTotal += 1;
          if (isOpen) markRead(); else recomputeUnread();
        }
      } catch (_) {}
    };
    src.onerror = function () {
      src.close();
      setTimeout(connectMonitorStream, 5000);
    };
  }

})();
