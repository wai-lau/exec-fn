// wai-lau.net/status. Times in the viewer's own zone (owner rule, 2026-11-27: the viewer's time
// zone, not UTC); the page carries UTC moments and, without script, stays in UTC.
(function () {
  var opts = {month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short"};
  document.querySelectorAll("time[datetime]").forEach(function (e) {
    var d = new Date(e.getAttribute("datetime"));
    // am/pm lowercase and attached, "12:01pm" (Wai, 2026-11-30), whatever spacing the locale uses.
    if (!isNaN(d)) e.textContent = d.toLocaleString(undefined, opts)
      .replace(/(\d)[\s\u202f]*([AaPp])\.?\s?[Mm]\.?(?![A-Za-z])/g, function (_, n, x) { return n + x.toLowerCase() + "m"; });
  });

  // Reload each minute (the page is rewritten every minute). Script does it rather than a meta refresh
  // (kept for no-script viewers in a <noscript>) so it can wait while the owner is typing a note.
  var editing = false;
  setInterval(function () { if (!editing) location.reload(); }, 60000);

  // Owner notes under each service (Wai, 2026-11-30): the Exec app answers 200 only to the owner's
  // session cookie, so a guest or a logged-out viewer never sees the editor. The page itself shows the
  // note to everyone; a note goes after 30 min of green (status-box/wai-status.py live_notes).
  fetch("/api/status/notes", {credentials: "same-origin", headers: {accept: "application/json"}})
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (j) { if (j) document.querySelectorAll(".st-comp[data-key]").forEach(addEditor); })
    .catch(function () {});

  function addEditor(sec) {
    var key = sec.getAttribute("data-key"), box = sec.querySelector(".st-row > div");
    var cur = sec.querySelector(".st-note");
    var btn = document.createElement("button");
    btn.className = "st-edit"; btn.type = "button"; btn.textContent = cur ? "[edit update]" : "[post update]";
    box.appendChild(btn);
    btn.addEventListener("click", function () { openEditor(sec, key, box, btn, cur); });
  }

  function openEditor(sec, key, box, btn, cur) {
    editing = true; btn.hidden = true;
    var form = document.createElement("form"); form.className = "st-form";
    var ta = document.createElement("textarea"); ta.maxLength = 500; ta.rows = 3;
    ta.value = cur ? cur.firstChild.textContent.trim() : "";
    var save = document.createElement("button"); save.type = "submit"; save.textContent = "[save]";
    var clear = document.createElement("button"); clear.type = "button"; clear.textContent = "[clear]";
    var cancel = document.createElement("button"); cancel.type = "button"; cancel.textContent = "[cancel]";
    var msg = document.createElement("span"); msg.className = "st-msg";
    form.append(ta, save, clear, cancel, msg); box.appendChild(form); ta.focus();
    function post(text) {
      msg.textContent = "saving...";
      fetch("/api/status/notes", {method: "POST", credentials: "same-origin",
        headers: {"content-type": "application/json", accept: "application/json"},
        body: JSON.stringify({key: key, text: text})})
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function () { msg.textContent = "saved; the public page shows it within a minute"; editing = false;
          setTimeout(function () { location.reload(); }, 61000); })
        .catch(function (e) { msg.textContent = "failed (" + e.message + ")"; });
    }
    form.addEventListener("submit", function (ev) { ev.preventDefault(); post(ta.value); });
    clear.addEventListener("click", function () { post(""); });
    cancel.addEventListener("click", function () { form.remove(); btn.hidden = false; editing = false; });
  }
})();
