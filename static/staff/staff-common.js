/* Shared by the kitchen and staff screens: staff PIN, API calls, alert chime, small helpers. */
window.Staff = (() => {
  "use strict";
  const MANAGER = document.body.dataset.scope === "manager";
  const KEY = MANAGER ? "managerPin" : "staffPin";
  let pin = "";
  try { pin = localStorage.getItem(KEY) || ""; } catch { /* storage blocked: ask each time */ }
  let asking = null;

  function askPin(message) {
    if (asking) return asking;
    asking = new Promise((resolve) => {
      const wrap = document.createElement("div");
      wrap.className = "overlay";
      wrap.innerHTML = `
        <form class="welcome-card pin-card">
          <span class="brand-mark brand-mark-lg" aria-hidden="true">${document.body.dataset.mark || "M"}</span>
          <h1>${MANAGER ? "Manager only" : "Staff only"}</h1>
          <p class="muted">${message}</p>
          <input class="pin-input" type="password" inputmode="numeric" autocomplete="off" aria-label="Staff PIN" autofocus>
          <button class="btn btn-gold btn-lg" type="submit">Unlock</button>
        </form>`;
      document.body.appendChild(wrap);
      const input = wrap.querySelector("input");
      setTimeout(() => input.focus(), 50);
      wrap.querySelector("form").addEventListener("submit", (e) => {
        e.preventDefault();
        pin = input.value.trim();
        try { localStorage.setItem(KEY, pin); } catch { /* fine */ }
        wrap.remove();
        asking = null;
        resolve();
      });
    });
    return asking;
  }

  async function api(path, body) {
    for (let attempt = 0; attempt < 5; attempt++) {
      const res = await fetch(path, {
        method: body === undefined ? "GET" : "POST",
        headers: { "Content-Type": "application/json", "X-Staff-Pin": pin },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      if (res.status === 401) { await askPin(pin ? "That PIN didn't work. Please try again." : `Enter the ${MANAGER ? "manager" : "staff"} PIN to continue.`); continue; }
      if (!res.ok) {
        let detail = "";
        try { detail = (await res.json()).detail; } catch { /* not JSON */ }
        const err = new Error(detail || `${path} failed (${res.status})`);
        err.status = res.status;
        throw err;
      }
      return res.json();
    }
    throw new Error("Not authorised");
  }

  let audioCtx = null;
  function enableSound(btn) {
    audioCtx = audioCtx || new AudioContext();
    if (btn) btn.innerHTML = "🔔 <span>Sound on</span>";
    chime();
  }
  function chime(urgent = false) {
    if (!audioCtx) return;
    const notes = urgent ? [988, 740, 988] : [880, 1320];
    notes.forEach((f, i) => {
      const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.frequency.value = f; o.type = "sine";
      const t = audioCtx.currentTime + i * 0.18;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.25, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.5);
      o.connect(g).connect(audioCtx.destination);
      o.start(t); o.stop(t + 0.55);
    });
  }

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function age(iso) {
    const mins = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 60000));
    return { mins, text: mins < 1 ? "just now" : `${mins} min` };
  }
  function startClock(el) {
    const tick = () => { el.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); };
    tick();
    setInterval(tick, 1000);
  }

  let toastEl = null, toastTimer = null;
  function toast(msg) {
    if (!toastEl) { toastEl = document.createElement("div"); toastEl.className = "toast"; document.body.appendChild(toastEl); }
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 3000);
  }

  const rupees = (n) => "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 });

  /** Minimal modal using the table screen's sheet styles. Returns {el, close}. */
  function modal(title, bodyHtml, { wide = false } = {}) {
    const wrap = document.createElement("div");
    wrap.className = "sheet";
    wrap.innerHTML = `
      <div class="sheet-backdrop" data-close></div>
      <div class="sheet-panel ${wide ? "sheet-panel-wide" : ""}">
        <header class="sheet-head"><h2>${title}</h2>
          <button class="icon-btn" data-close aria-label="Close"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
        </header>
        <div class="modal-body">${bodyHtml}</div>
      </div>`;
    document.body.appendChild(wrap);
    const close = () => wrap.remove();
    wrap.addEventListener("click", (e) => { if (e.target.closest("[data-close]")) close(); });
    return { el: wrap, close };
  }

  /**
   * Live data for a screen: load once (this also asks for the PIN if needed), then keep one open
   * connection; the server pushes new data only when something changes. Reconnects by itself.
   * onData is only called when the data actually differs from what's on screen.
   */
  async function live(snapshotPath, eventsPath, onData) {
    let last = "";
    const handle = (data) => {
      const sig = JSON.stringify(data);
      if (sig === last) return;
      last = sig;
      onData(data);
    };
    try { handle(await api(snapshotPath)); } catch (e) { console.error(e); }
    // The live connection can't send the PIN header, so pass it as a same-site cookie (kept out of URLs and logs).
    document.cookie = `staffPin=${encodeURIComponent(pin)}; path=/api/; SameSite=Strict`;
    const es = new EventSource(eventsPath);
    es.onmessage = (e) => { try { handle(JSON.parse(e.data)); } catch (err) { console.error(err); } };
    return { refresh: async () => { try { handle(await api(snapshotPath)); } catch (e) { console.error(e); } } };
  }

  return { api, chime, enableSound, esc, age, startClock, toast, rupees, modal, live };
})();
