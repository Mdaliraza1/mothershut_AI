/* Mothershut table screen.
 * Voice goes browser <-> OpenAI Realtime (WebRTC) with a short-lived key from our server.
 * Every tool call Maya makes is run on our server (/api/table/{n}/tool), so order, kitchen
 * and billing logic is shared with the terminal waiter.
 */
(() => {
  "use strict";

  let bound = null;
  try { bound = localStorage.getItem("boundTable"); } catch { /* storage blocked */ }
  if (bound && bound !== document.body.dataset.table) {
    location.replace(`/table?table=${encodeURIComponent(bound)}`);
    return;
  }
  const TABLE = Number(document.body.dataset.table) || 1;
  const IDLE_SLEEP_MS = 90_000;
  const MAX_DISHES_ON_STAGE = 4;

  const $ = (id) => document.getElementById(id);
  const el = {
    body: document.body,
    orb: $("orb"), statusText: $("statusText"), dishes: $("dishes"), captions: $("captions"),
    micBtn: $("micBtn"), menuBtn: $("menuBtn"), billBtn: $("billBtn"),
    langSelect: $("langSelect"), brandName: $("brandName"), partyChip: $("partyChip"), orderParty: $("orderParty"),
    orderPanel: $("orderPanel"), sheetHandle: $("sheetHandle"), orderSummary: $("orderSummary"),
    orderLines: $("orderLines"), orderEmpty: $("orderEmpty"), orderSubtotal: $("orderSubtotal"),
    sendKitchenBtn: $("sendKitchenBtn"), askBillBtn: $("askBillBtn"),
    menuSheet: $("menuSheet"), menuTabs: $("menuTabs"), menuGrid: $("menuGrid"), menuSearch: $("menuSearch"), vegOnly: $("vegOnly"),
    billSheet: $("billSheet"), billNo: $("billNo"), billLines: $("billLines"), billTotals: $("billTotals"), billGrand: $("billGrand"), billTax: $("billTax"),
    payChoose: $("payChoose"), payWait: $("payWait"), splitMinus: $("splitMinus"), splitPlus: $("splitPlus"),
    splitCount: $("splitCount"), splitEach: $("splitEach"), payQrWrap: $("payQrWrap"), payQr: $("payQr"),
    payStaff: $("payStaff"), payAmount: $("payAmount"), payNote: $("payNote"), paidBtn: $("paidBtn"), changePayBtn: $("changePayBtn"),
    serviceBtn: $("serviceBtn"), serviceSheet: $("serviceSheet"),
    welcome: $("welcome"), welcomeGreeting: $("welcomeGreeting"), welcomeName: $("welcomeName"), langChips: $("langChips"),
    welcomeTalk: $("welcomeTalk"), welcomeMenu: $("welcomeMenu"),
    thanks: $("thanks"), newTableBtn: $("newTableBtn"),
    toast: $("toast"), remoteAudio: $("remoteAudio"),
    dishStage: $("dishStage"), dishClose: $("dishClose"),
    notice: $("notice"), noticeText: $("noticeText"), noticeClose: $("noticeClose"),
  };

  const STATUS = {
    idle: "Tap to talk to Maya",
    connecting: "Connecting to Maya…",
    listening: "Listening…",
    thinking: "Maya is thinking…",
    speaking: "Maya is speaking",
  };

  let menu = [];              // [{category, items:[card]}]
  let dishByName = new Map(); // name -> card
  let dishMatchers = [];      // [{re, name}] longest names first
  let state = null;           // last table state from the server
  let splitWays = 1;
  let changingPayment = false;
  let lastBillNo = null;

  // Voice session
  let pc = null, dc = null, micStream = null;
  let micTrack = null, pttTimer = null;
  let connected = false, speaking = false, toolBusy = false;
  let lastActivity = Date.now();
  let stateSig = "";
  let resting = false;
  let closingAfterGoodbye = false, goodbyeStarted = false;
  let responseText = "";
  let responseDishes = new Set();
  // Dish photos follow the conversation: a new reply about dishes replaces the old cards, and they
  // go away on their own (after a while, when added, when the order is sent or the bill opens).
  const DISH_TTL_MS = 40_000;
  let dishTimer = null, freshResponse = false;
  const captionByItem = new Map();
  let audioCtx = null, micAnalyser = null, outAnalyser = null;

  // ---------- Helpers ----------
  const rupees = (n) => "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 });
  const escapeHtml = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const hue = (s) => { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) % 360; return 15 + (h % 40); };
  const initials = (s) => s.replace(/\(.*?\)/g, "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();

  async function api(path, body) {
    const res = await fetch(path, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(`${path} failed (${res.status})`);
    return res.json();
  }

  let toastTimer = null;
  function toast(msg) {
    el.toast.textContent = msg;
    el.toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.toast.classList.remove("show"), 2800);
  }

  function setStatus(s) {
    el.body.dataset.state = s;
    if (s !== "idle") resting = false;
    el.statusText.textContent = s === "idle" && resting ? "Maya is resting — tap to continue" : STATUS[s] || "";
  }

  function imageHtml(card) {
    if (card.image) return `<img src="${card.image}" alt="${escapeHtml(card.name)}" loading="lazy">`;
    return `<div class="ph" style="--h:${hue(card.name)}">${escapeHtml(initials(card.name))}</div>`;
  }

  const ICON_CHILLI = '<svg viewBox="0 0 24 24"><path d="M12.5 3c.4 1.6 1.4 2.4 2.9 2.6C19 6 21 9.2 20 13c-1.3 5-7 8-14 8-1.6 0-2.4-1.3-1.2-2.2C9 15.6 10.6 12 10.5 7.8 10.4 6 11.2 4.3 12.5 3z"/></svg>';
  const ICON_PLUS = '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>';

  const LOCKED = new Set(["cooking", "ready", "served"]);
  const lineFor = (name) => state?.lines.find((l) => l.name === name);

  function stepperHtml(name, qty, locked, cls = "") {
    const n = escapeHtml(name);
    const lockTitle = locked ? ' title="Being prepared — can\'t reduce"' : "";
    return `<span class="qty ${cls}">
        <button data-qty-dec="${n}" aria-label="One less ${n}" ${locked ? "disabled" : ""}${lockTitle}>−</button>
        <span>${qty}</span>
        <button data-qty-inc="${n}" aria-label="One more ${n}">+</button>
      </span>`;
  }

  function dishActionHtml(card) {
    const line = lineFor(card.name);
    if (line) return stepperHtml(card.name, line.qty, LOCKED.has(line.status), "qty-card");
    return `<button class="add-btn" data-add="${escapeHtml(card.name)}" ${card.available ? "" : "disabled"}>${ICON_PLUS}<span>Add</span></button>`;
  }

  /** Keep every visible dish card's Add / stepper in sync with the order (stage and menu). */
  function refreshDishActions() {
    document.querySelectorAll("[data-action-for]").forEach((node) => {
      const card = dishByName.get(node.dataset.actionFor);
      if (!card) return;
      const html = dishActionHtml(card);
      if (node.dataset.html !== html) { node.innerHTML = html; node.dataset.html = html; }
    });
  }

  function dishCardHtml(card) {
    const spice = card.spice > 0 ? `<span class="spice" title="Spice level ${card.spice} of 3">${ICON_CHILLI.repeat(card.spice)}</span>` : "";
    return `
      <article class="dish" data-name="${escapeHtml(card.name)}">
        <div class="dish-img">${imageHtml(card)}${card.available ? "" : `<span class="dish-badge">${escapeHtml(card.reason)}</span>`}</div>
        <div class="dish-body">
          <div class="dish-title"><span class="veg-dot ${card.veg ? "veg" : "nonveg"}" title="${card.veg ? "Veg" : "Non-veg"}"></span><h3>${escapeHtml(card.name)}</h3></div>
          ${card.description ? `<p class="dish-desc">${escapeHtml(card.description)}</p>` : ""}
          ${card.allergens ? `<p class="dish-allergens">Contains: ${escapeHtml(card.allergens)}</p>` : ""}
          <div class="dish-foot">
            <span><span class="price">${rupees(card.price)}</span>${spice}</span>
            <span class="dish-action" data-action-for="${escapeHtml(card.name)}">${dishActionHtml(card)}</span>
          </div>
        </div>
      </article>`;
  }

  // ---------- Menu ----------
  async function loadMenu() {
    menu = await api("/api/menu");
    dishByName = new Map();
    const matchers = [];
    for (const cat of menu) {
      for (const card of cat.items) {
        dishByName.set(card.name, card);
        const aliases = new Set([card.name, card.name.replace(/\s*\(.*?\)\s*/g, " ").trim()]);
        for (const a of aliases) if (a.length >= 3) matchers.push({ name: card.name, alias: a });
      }
    }
    matchers.sort((a, b) => b.alias.length - a.alias.length);
    dishMatchers = matchers.map((m) => ({ name: m.name, re: new RegExp(`(^|[^\\p{L}])${escapeRe(m.alias)}(?![\\p{L}])`, "iu") }));
    renderMenuTabs();
    renderMenuGrid();
  }

  let activeCategory = null;
  function renderMenuTabs() {
    const cats = ["All", ...menu.map((c) => c.category)];
    el.menuTabs.innerHTML = cats.map((c) =>
      `<button class="tab" role="tab" data-cat="${escapeHtml(c)}" aria-selected="${(activeCategory || "All") === c}">${escapeHtml(c)}</button>`).join("");
  }

  function renderMenuGrid() {
    const q = el.menuSearch.value.trim().toLowerCase();
    const vegOnly = el.vegOnly.checked;
    let html = "";
    for (const cat of menu) {
      if (activeCategory && activeCategory !== cat.category && !q) continue;
      const items = cat.items.filter((d) =>
        (!vegOnly || d.veg) && (!q || d.name.toLowerCase().includes(q) || (d.description || "").toLowerCase().includes(q)));
      if (!items.length) continue;
      html += `<h3 class="menu-cat">${escapeHtml(cat.category)}</h3>` + items.map(dishCardHtml).join("");
    }
    el.menuGrid.innerHTML = html || `<p class="menu-empty">No dishes match your search.</p>`;
  }

  function openSheet(sheet) { sheet.hidden = false; }
  function closeSheet(sheet) { sheet.hidden = true; }

  // ---------- Dishes on stage ----------
  function showDishes(cards, { replace = false } = {}) {
    const current = replace ? [] : [...el.dishes.querySelectorAll(".dish")].map((n) => n.dataset.name);
    let names = current.slice();
    for (const c of cards) {
      if (!c) continue;
      names = names.filter((n) => n !== c.name);
      names.push(c.name);
    }
    names = names.slice(-MAX_DISHES_ON_STAGE);
    const existing = new Set([...el.dishes.children].map((n) => n.dataset.name));
    // Keep existing nodes (no re-animation), append new ones.
    for (const node of [...el.dishes.children]) if (!names.includes(node.dataset.name)) node.remove();
    for (const n of names) {
      if (existing.has(n) && el.dishes.querySelector(`[data-name="${CSS.escape(n)}"]`)) continue;
      el.dishes.insertAdjacentHTML("beforeend", dishCardHtml(dishByName.get(n)));
    }
    const last = cards[cards.length - 1];
    el.dishes.querySelectorAll(".dish").forEach((d) => d.classList.toggle("is-current", !!last && d.dataset.name === last.name));
    const cur = last && el.dishes.querySelector(`[data-name="${CSS.escape(last.name)}"]`);
    if (cur) cur.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
    el.dishStage.classList.remove("leaving");
    updateDishStage();
    clearTimeout(dishTimer);
    dishTimer = setTimeout(clearDishes, DISH_TTL_MS);
    el.captions.scrollTop = el.captions.scrollHeight;
  }

  function updateDishStage() {
    const has = el.dishes.children.length > 0;
    el.dishStage.hidden = !has;
    el.body.classList.toggle("has-dishes", has);
  }

  function clearDishes() {
    clearTimeout(dishTimer);
    if (!el.dishes.children.length) return;
    el.dishStage.classList.add("leaving");
    setTimeout(() => {
      if (!el.dishStage.classList.contains("leaving")) return;  // new dishes arrived meanwhile
      el.dishes.innerHTML = "";
      el.dishStage.classList.remove("leaving");
      updateDishStage();
    }, 280);
  }

  el.dishClose.addEventListener("click", clearDishes);
  // Phones: swipe the cards up or down to dismiss them.
  let touchY = null;
  el.dishStage.addEventListener("touchstart", (e) => { touchY = e.touches[0].clientY; }, { passive: true });
  el.dishStage.addEventListener("touchend", (e) => {
    if (touchY !== null && Math.abs(e.changedTouches[0].clientY - touchY) > 70) clearDishes();
    touchY = null;
  });

  /** Show cards for dishes Maya names while she speaks (no extra round-trip). */
  function matchDishesIn(text) {
    const found = [];
    let rest = text;
    for (const m of dishMatchers) {
      if (responseDishes.has(m.name)) { rest = rest.replace(m.re, "$1 "); continue; }
      const hit = rest.match(m.re);
      if (hit) {
        responseDishes.add(m.name);
        found.push({ name: m.name, at: hit.index });
        rest = rest.replace(m.re, "$1 ");  // so "Butter Naan" doesn't also match "Naan"
      }
    }
    if (found.length) {
      // The first dishes Maya names in a new reply replace what's on screen; later ones in the same reply join them.
      showDishes(found.sort((a, b) => a.at - b.at).map((f) => dishByName.get(f.name)), { replace: freshResponse });
      freshResponse = false;
    }
  }

  // ---------- Captions ----------
  function caption(key, role, text, pending = false) {
    let node = key && captionByItem.get(key);
    if (!node) {
      node = document.createElement("div");
      node.className = `cap ${role}`;
      el.captions.appendChild(node);
      if (key) captionByItem.set(key, node);
      while (el.captions.children.length > 12) el.captions.firstElementChild.remove();
    }
    node.textContent = text;
    node.classList.toggle("pending", pending);
    el.captions.scrollTop = el.captions.scrollHeight;
  }

  // ---------- Kitchen notices ----------
  // The kitchen can message the table (a dish ran out, a delay). If Maya is talking, she says it;
  // otherwise it shows on screen and Maya mentions it next time she's called.
  const relayed = new Set();
  function relayNotices(notices) {
    const fresh = notices.filter((n) => !relayed.has(n.id));
    if (!fresh.length) return;
    fresh.forEach((n) => relayed.add(n.id));
    const text = fresh.map((n) => n.text.replace(/;? ?suggest an alternative\.?$/i, ".")).join(" ");
    el.noticeText.textContent = text;
    el.notice.hidden = false;
    if (connected) {
      send({ type: "conversation.item.create", item: { type: "message", role: "user", content: [{ type: "input_text", text: `[Kitchen] ${fresh.map((n) => n.text).join(" ")}` }] } });
      send({ type: "response.create" });
      markNoticesTold(fresh.map((n) => n.id));
    }
  }
  function markNoticesTold(ids) {
    if (!ids.length) return;
    api(`/api/table/${TABLE}/notices/told`, { ids }).then((r) => {
      if (connected && r.instructions) send({ type: "session.update", session: { type: "realtime", instructions: r.instructions } });
    }).catch(() => {});
  }
  el.noticeClose.addEventListener("click", () => {
    el.notice.hidden = true;
    markNoticesTold((state?.notices || []).map((n) => n.id));
  });

  // ---------- Order panel ----------
  const LINE_STATUS = { pending: "Not sent yet", new: "Sent to kitchen", cooking: "Being prepared", ready: "On its way", served: "Served" };

  function applyState(s) {
    stateSig = JSON.stringify(s);  // the matching live push then won't redraw it again
    const prev = state;
    state = s;
    if (prev) {
      // Let the guest know when the kitchen sends something out.
      const before = new Map(prev.lines.map((l) => [l.name, l.status]));
      const ready = s.lines.filter((l) => l.status === "ready" && before.get(l.name) !== "ready").map((l) => l.name);
      if (ready.length) toast(`${ready.join(", ")} ${ready.length > 1 ? "are" : "is"} on the way to your table`);
      // Staff confirmed the payment from their screen.
      if (prev.payment && !s.payment && !s.lines.length && el.thanks.hidden) showThanks();
    }
    el.body.classList.toggle("ptt", !!s.voice_mode?.tap_to_talk);
    relayNotices(s.notices || []);
    el.brandName.textContent = s.restaurant;
    el.welcomeName.textContent = s.restaurant;
    el.langSelect.value = s.language;
    el.partyChip.hidden = !s.party;
    el.partyChip.textContent = s.party;
    el.partyChip.title = s.party;
    el.orderParty.textContent = s.party ? `Table ${s.table} · ${s.party.split(" · ")[0]}` : `Table ${s.table}`;
    el.langChips.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === s.language)));
    renderOrder();
    renderBill();
    refreshDishActions();
  }

  function renderOrder() {
    const lines = state.lines;
    const count = lines.reduce((n, l) => n + l.qty, 0);
    el.orderEmpty.hidden = lines.length > 0;
    el.orderSubtotal.textContent = rupees(state.subtotal);
    el.orderSummary.textContent = count ? `${count} item${count > 1 ? "s" : ""} · ${rupees(state.subtotal)}` : "No items yet";
    el.sendKitchenBtn.hidden = !state.has_pending;
    el.askBillBtn.disabled = !lines.length;
    el.askBillBtn.textContent = state.bill ? "View bill" : "Ask for the bill";
    // Keyed, in-place update: unchanged rows are left alone (no flicker), changed rows only have their
    // text and buttons replaced (the photo stays), and only newly added dishes animate in.
    const rows = new Map([...el.orderLines.children].map((li) => [li.dataset.name, li]));
    const keep = new Set(lines.map((l) => l.name));
    rows.forEach((li, name) => { if (!keep.has(name)) li.remove(); });
    lines.forEach((l, i) => {
      const main = lineMainHtml(l), right = lineRightHtml(l);
      let li = rows.get(l.name);
      if (!li) {
        li = document.createElement("li");
        li.className = "line enter";
        li.dataset.name = l.name;
        li.innerHTML = `<div class="line-thumb">${imageHtml(l)}</div><div class="line-main"></div><div class="line-right"></div>`;
      }
      if (li.dataset.main !== main) { li.querySelector(".line-main").innerHTML = main; li.dataset.main = main; }
      if (li.dataset.right !== right) { li.querySelector(".line-right").innerHTML = right; li.dataset.right = right; }
      if (el.orderLines.children[i] !== li) el.orderLines.insertBefore(li, el.orderLines.children[i] || null);
    });
  }

  function lineMainHtml(l) {
    return `
          <div class="line-name"><span class="veg-dot ${l.veg ? "veg" : "nonveg"}"></span><span>${escapeHtml(l.name)}</span></div>
          ${l.notes ? `<div class="line-notes">${escapeHtml(l.notes)}</div>` : ""}
          <span class="line-status ${l.status}">${LINE_STATUS[l.status] || "Sent to kitchen"}${l.status === "cooking" && l.eta_min ? ` · ~${l.eta_min} min` : ""}</span>`;
  }

  function lineRightHtml(l) {
    return `
          <div class="line-ctrls">
            ${stepperHtml(l.name, l.qty, LOCKED.has(l.status))}
            <button class="line-x" data-remove="${escapeHtml(l.name)}" aria-label="Remove ${escapeHtml(l.name)}" ${LOCKED.has(l.status) ? 'disabled title="Being prepared — can\'t cancel"' : ""}>
              <svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18"/></svg>
            </button>
          </div>
          <span class="line-price">${rupees(l.price * l.qty)}</span>`;
  }

  // ---------- Bill & payment ----------
  let billSig = "";
  function renderBill() {
    const bill = state.bill;
    if (!bill) { lastBillNo = null; billSig = ""; return; }
    const sig = JSON.stringify([bill, state.payment, changingPayment, splitWays]);
    if (sig === billSig) return;
    billSig = sig;
    el.billNo.textContent = `Bill ${bill.bill_no} · Table ${bill.table}` + (bill.guest ? ` · ${bill.guest.split(" · ")[0]}` : "");
    el.billLines.innerHTML = bill.lines.map((l) => `
      <li><span>${escapeHtml(l.item)}</span><span>${rupees(l.amount)}</span>
      <span class="meta">${l.qty} × ${rupees(l.rate)}${l.notes ? " · " + escapeHtml(l.notes) : ""}</span></li>`).join("");
    const half = bill.gst_percent / 2;
    let totals = `<dt>Subtotal</dt><dd>${rupees(bill.subtotal)}</dd>`;
    if (bill.service_charge) totals += `<dt>Service charge (${bill.service_charge_percent}%)</dt><dd>${rupees(bill.service_charge)}</dd>`;
    if (bill.round_off) totals += `<dt>Round off</dt><dd>${bill.round_off > 0 ? "+" : ""}${bill.round_off.toFixed(2)}</dd>`;
    el.billTotals.innerHTML = totals;
    el.billGrand.textContent = rupees(bill.grand_total);
    el.billTax.textContent = `Inclusive of GST · CGST ${half}% ${rupees(bill.cgst)} · SGST ${half}% ${rupees(bill.sgst)}`;
    updateSplit();

    const p = state.payment;
    const waiting = p && !changingPayment;
    el.payChoose.hidden = !!waiting;
    el.payWait.hidden = !waiting;
    if (waiting) {
      const each = p.split_ways > 1 ? ` each · split ${p.split_ways} ways` : "";
      el.payAmount.textContent = rupees(p.per_person) + each;
      const qr = p.method === "upi" && p.upi_link;
      el.payQrWrap.hidden = !qr;
      el.payStaff.hidden = !!qr;
      if (qr && el.payQr.dataset.link !== p.upi_link) {
        el.payQr.innerHTML = "";
        el.payQr.dataset.link = p.upi_link;
        if (window.QRCode) new QRCode(el.payQr, { text: p.upi_link, width: 200, height: 200, colorDark: "#1a1208", colorLight: "#ffffff", correctLevel: QRCode.CorrectLevel.M });
      }
      el.payNote.textContent = {
        upi: qr ? "Scan the code to pay. Tap below once it's done." : "A member of our staff is bringing the UPI QR to your table.",
        card: "A member of our staff is on the way with the card machine.",
        cash: "A member of our staff will be with you shortly to collect the payment.",
      }[p.method];
      // Only a UPI QR payment can be confirmed by the guest; cash and card are confirmed by staff.
      el.paidBtn.hidden = !qr;
      el.paidBtn.textContent = "I've paid";
    }
    // Open the bill automatically the first time it appears (or when it is regenerated).
    if (bill.bill_no !== lastBillNo) {
      lastBillNo = bill.bill_no;
      openSheet(el.billSheet);
    }
  }

  function updateSplit() {
    el.splitCount.textContent = splitWays;
    el.splitEach.textContent = state.bill && splitWays > 1 ? `${rupees(Math.ceil(state.bill.grand_total / splitWays))} each` : "";
  }

  /** Table is paid: show thanks, let Maya say goodbye, then hang up (with a fallback if no audio comes). */
  function endAfterGoodbye() {
    showThanks();
    if (!connected) return;
    closingAfterGoodbye = true;
    setTimeout(() => { if (closingAfterGoodbye) disconnect(); }, 20_000);
  }

  function showThanks() {
    el.thanks.hidden = false;
    closeSheet(el.billSheet);
    closeSheet(el.menuSheet);
    setTimeout(resetForNewGuests, 15_000);
  }

  async function resetForNewGuests() {
    if (el.thanks.hidden) return;
    el.thanks.hidden = true;
    if (connected) disconnect();
    clearDishes();
    el.captions.innerHTML = "";
    captionByItem.clear();
    splitWays = 1; changingPayment = false;
    applyState(await api(`/api/table/${TABLE}/state`));
    showWelcome();
  }

  function showWelcome() {
    const h = new Date().getHours();
    el.welcomeGreeting.textContent = h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
    el.welcome.hidden = false;
  }

  // ---------- Tools ----------
  async function runTool(name, args) {
    const r = await api(`/api/table/${TABLE}/tool`, { name, arguments: args || {} });
    applyState(r.state);
    if (r.dishes && r.dishes.length) showDishes(r.dishes, { replace: true });
    if (name === "confirm_order" || name === "get_bill") clearDishes();
    return r;
  }

  /** Model asked for tools: run them on our server, hand results back, refresh Maya's instructions, let her reply. */
  async function handleToolCalls(calls) {
    toolBusy = true;
    setStatus("thinking");
    let instructions = null, closed = false;
    const seen = new Set();
    try {
      for (const c of calls) {
        let args = {};
        try { args = JSON.parse(c.arguments || "{}"); } catch { /* keep empty */ }
        // The model sometimes emits the same call twice in one response (e.g. two identical add_item); run it once.
        const key = c.name + JSON.stringify(args);
        if (seen.has(key)) {
          send({ type: "conversation.item.create", item: { type: "function_call_output", call_id: c.call_id, output: "Duplicate of the call just above; ignored (already done)." } });
          continue;
        }
        seen.add(key);
        let r;
        try { r = await runTool(c.name, args); }
        catch (e) { r = { output: "That didn't go through, please try again.", instructions: null }; console.error(e); }
        send({ type: "conversation.item.create", item: { type: "function_call_output", call_id: c.call_id, output: r.output } });
        if (r.instructions) instructions = r.instructions;
        if (r.closed) closed = true;
      }
      if (instructions) send({ type: "session.update", session: { type: "realtime", instructions } });
      send({ type: "response.create" });
      if (closed) endAfterGoodbye();
    } finally {
      toolBusy = false;
    }
  }

  // Quantity taps are often rapid (+ + +): update the order on every tap, but tell Maya once,
  // after the guest pauses, so she doesn't start talking after each tap.
  const qtyNotes = new Map();
  let qtyNoteTimer = null;
  async function quantityTap(name, qty) {
    try {
      const r = await runTool("set_quantity", { item: name, quantity: qty });
      const summary = r.output.split(/(?<=\.)\s/)[0];
      // Refused (out of stock, already being cooked…): say why. Otherwise the screen already shows it.
      if (!/^Removed|\bis now\b/.test(r.output)) { toast(r.output.split(" Explain")[0]); return; }
      if (!connected) return;
      qtyNotes.set(name, summary);
      clearTimeout(qtyNoteTimer);
      qtyNoteTimer = setTimeout(() => {
        if (!connected || !qtyNotes.size) { qtyNotes.clear(); return; }
        const text = [...qtyNotes.values()].join(" ");
        qtyNotes.clear();
        send({ type: "conversation.item.create", item: { type: "message", role: "user", content: [{ type: "input_text", text: `[Screen] Guest changed quantities on screen: ${text}` }] } });
        send({ type: "session.update", session: { type: "realtime", instructions: r.instructions } });
        send({ type: "response.create" });
      }, 1500);
    } catch (e) {
      console.error(e);
      toast("Something went wrong. Please try again.");
    }
  }

  /** A tap on the screen: run the action, then let Maya know so she can acknowledge it naturally. */
  async function screenAction(name, args, description) {
    try {
      const r = await runTool(name, args);
      if (r.closed) endAfterGoodbye();
      if (connected) {
        send({ type: "conversation.item.create", item: { type: "message", role: "user", content: [{ type: "input_text", text: `[Screen] ${description}. Result: ${r.output}` }] } });
        send({ type: "session.update", session: { type: "realtime", instructions: r.instructions } });
        send({ type: "response.create" });
      } else {
        toast(r.output.split(/(?<=\.)\s/)[0]);
      }
      return r;
    } catch (e) {
      console.error(e);
      toast("Something went wrong. Please try again.");
    }
  }

  // ---------- Voice (WebRTC) ----------
  function send(obj) {
    if (dc && dc.readyState === "open") dc.send(JSON.stringify(obj));
  }

  async function connect() {
    if (connected || pc) return;
    el.welcome.hidden = true;
    setStatus("connecting");
    el.body.classList.add("connected");
    try {
      const session = await api(`/api/table/${TABLE}/session`, {});
      const mode = state?.voice_mode || {};
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: !mode.noisy },
      });
      micTrack = micStream.getAudioTracks()[0];
      pc = new RTCPeerConnection();
      pc.ontrack = (e) => { el.remoteAudio.srcObject = e.streams[0]; attachAnalyser(e.streams[0], "out"); };
      micStream.getTracks().forEach((t) => pc.addTrack(t, micStream));
      attachAnalyser(micStream, "mic");
      let dropTimer = null;
      pc.onconnectionstatechange = () => {
        const st = pc?.connectionState;
        if (st === "connected") { clearTimeout(dropTimer); dropTimer = null; }
        // "disconnected" is often a brief Wi-Fi blip that recovers by itself: give it a few seconds.
        if (st === "disconnected" && !dropTimer) {
          dropTimer = setTimeout(() => { if (pc?.connectionState !== "connected") { toast("Connection lost — tap the mic to continue."); disconnect(); } }, 8000);
        }
        if (st === "failed") { clearTimeout(dropTimer); toast("Connection lost — tap the mic to continue."); disconnect(); }
      };

      dc = pc.createDataChannel("oai-events");
      dc.onmessage = (e) => { try { onEvent(JSON.parse(e.data)); } catch (err) { console.error(err); } };
      dc.onopen = () => {
        connected = true;
        lastActivity = Date.now();
        // Restore the conversation so "yes, that one" still works after Maya went to sleep.
        for (const t of session.history) {
          const type = t.role === "user" ? "input_text" : "output_text";
          send({ type: "conversation.item.create", item: { type: "message", role: t.role, content: [{ type, text: t.content }] } });
        }
        send({ type: "response.create", response: { instructions: session.greeting_instructions } });
        setStatus("thinking");
        if (isPtt()) setMic(false);
        // The greeting already includes any pending kitchen notices.
        const pending = (state?.notices || []).map((n) => n.id);
        pending.forEach((id) => relayed.add(id));
        markNoticesTold(pending);
      };

      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      const sdpRes = await fetch("https://api.openai.com/v1/realtime/calls", {
        method: "POST",
        body: offer.sdp,
        headers: { Authorization: `Bearer ${session.client_secret}`, "Content-Type": "application/sdp" },
      });
      if (!sdpRes.ok) throw new Error(`Realtime call failed (${sdpRes.status})`);
      await pc.setRemoteDescription({ type: "answer", sdp: await sdpRes.text() });
    } catch (e) {
      console.error(e);
      toast(e.name === "NotAllowedError" ? "Please allow microphone access to talk to Maya." : "Couldn't reach Maya. Please try again.");
      disconnect();
    }
  }

  const isPtt = () => !!state?.voice_mode?.tap_to_talk;
  const isNoisy = () => !!state?.voice_mode?.noisy;

  /** Tap-to-talk: the mic only sends audio for one sentence after the guest taps. */
  function setMic(on) {
    if (micTrack) micTrack.enabled = on;
    el.body.classList.toggle("mic-live", on && isPtt());
    clearTimeout(pttTimer);
    if (on && isPtt()) pttTimer = setTimeout(() => { setMic(false); if (!speaking) el.statusText.textContent = "Tap the mic and speak"; }, 8000);
  }

  function disconnect() {
    clearTimeout(pttTimer);
    micTrack = null;
    el.body.classList.remove("mic-live");
    connected = false; speaking = false; closingAfterGoodbye = false; goodbyeStarted = false;
    try { dc && dc.close(); } catch { /* already closed */ }
    try { pc && pc.close(); } catch { /* already closed */ }
    if (micStream) micStream.getTracks().forEach((t) => t.stop());
    pc = dc = micStream = null;
    micAnalyser = outAnalyser = null;
    el.body.classList.remove("connected");
    setStatus("idle");
  }

  function onEvent(ev) {
    switch (ev.type) {
      case "input_audio_buffer.speech_started":
        lastActivity = Date.now();
        clearTimeout(pttTimer);
        setStatus("listening");
        caption(ev.item_id, "user", "…", true);
        break;
      case "input_audio_buffer.speech_stopped":
        lastActivity = Date.now();
        if (isPtt()) setMic(false);
        setStatus("thinking");
        break;
      case "conversation.item.input_audio_transcription.completed": {
        const text = (ev.transcript || "").trim();
        if (isNoisy() && !isMeaningful(text)) {
          // Noisy room: background chatter or a stray sound — drop it so Maya neither answers nor remembers it.
          captionByItem.get(ev.item_id)?.remove();
          send({ type: "conversation.item.delete", item_id: ev.item_id });
          if (!speaking) setStatus("listening");
          break;
        }
        if (text) {
          caption(ev.item_id, "user", text);
          api(`/api/table/${TABLE}/history`, { role: "user", text }).catch(() => {});
        } else {
          captionByItem.get(ev.item_id)?.remove();
        }
        // In noisy mode the server waits for us to approve the turn before Maya replies.
        if (isNoisy()) send({ type: "response.create" });
        break;
      }
      case "response.created":
        responseText = "";
        responseDishes = new Set();
        freshResponse = true;
        break;
      case "response.output_audio_transcript.delta":
        responseText += ev.delta || "";
        caption(ev.item_id, "maya", responseText);
        matchDishesIn(responseText);
        break;
      case "response.output_audio_transcript.done":
        if (ev.transcript) {
          caption(ev.item_id, "maya", ev.transcript);
          api(`/api/table/${TABLE}/history`, { role: "assistant", text: ev.transcript }).catch(() => {});
        }
        break;
      case "output_audio_buffer.started":
        speaking = true;
        if (closingAfterGoodbye) goodbyeStarted = true;
        setStatus("speaking");
        break;
      case "output_audio_buffer.stopped":
      case "output_audio_buffer.cleared":
        speaking = false;
        lastActivity = Date.now();
        if (goodbyeStarted) { disconnect(); break; }
        if (!toolBusy) setStatus("listening");
        break;
      case "response.done": {
        const calls = (ev.response?.output || []).filter((o) => o.type === "function_call");
        if (calls.length) handleToolCalls(calls);
        else if (!speaking) setStatus("listening");
        break;
      }
      case "error":
        console.warn("Realtime error", ev.error);
        break;
    }
  }

  // Orb reacts to Maya's voice while she speaks, and to the guest's voice while listening.
  function attachAnalyser(stream, which) {
    try {
      audioCtx = audioCtx || new AudioContext();
      const src = audioCtx.createMediaStreamSource(stream);
      const an = audioCtx.createAnalyser();
      an.fftSize = 512;
      src.connect(an);
      if (which === "mic") micAnalyser = an; else outAnalyser = an;
    } catch { /* level meter is cosmetic */ }
  }

  const buf = new Uint8Array(512);
  function levelOf(an) {
    if (!an) return 0;
    an.getByteTimeDomainData(buf);
    let sum = 0;
    for (let i = 0; i < an.fftSize; i++) { const v = (buf[i] - 128) / 128; sum += v * v; }
    return Math.min(1, Math.sqrt(sum / an.fftSize) * 4);
  }
  let smooth = 0;
  (function animate() {
    const micLevel = connected ? levelOf(micAnalyser) : 0;
    if (micLevel > 0.12) lastActivity = Date.now();  // someone is talking near the tablet
    const target = speaking ? levelOf(outAnalyser) : el.body.dataset.state === "listening" ? micLevel * 0.6 : 0;
    smooth += (target - smooth) * 0.25;
    el.orb.style.setProperty("--level", smooth.toFixed(3));
    requestAnimationFrame(animate);
  })();

  // Using the screen counts as activity too (browsing the menu, changing quantities...).
  ["pointerdown", "keydown", "wheel", "touchmove"].forEach((t) => document.addEventListener(t, () => { lastActivity = Date.now(); }, { passive: true }));

  // Put Maya to sleep after a quiet spell, to save cost. Tap to wake her.
  setInterval(() => {
    if (connected && !speaking && !toolBusy && Date.now() - lastActivity > IDLE_SLEEP_MS) {
      disconnect();
      resting = true;
      setStatus("idle");
    }
  }, 2000);

  // ---------- Events ----------
  // Same rules as the server's is_meaningful_utterance: at least 2 letters, mostly English/Hindi/Bengali
  // script, and not just a filler sound.
  const FILLERS = new Set(["uh", "um", "umm", "hmm", "hm", "mm", "mmm", "ah", "aah", "oh", "eh", "huh", "er", "erm"]);
  function isMeaningful(text) {
    const letters = [...(text || "")].filter((c) => /[\p{L}\p{M}]/u.test(c));
    if (letters.length < 2) return false;
    const supported = letters.filter((c) => c.charCodeAt(0) < 128 || (c.charCodeAt(0) >= 0x0900 && c.charCodeAt(0) <= 0x09ff)).length;
    if (supported / letters.length < 0.6) return false;
    const words = text.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);
    return !words.every((w) => FILLERS.has(w));
  }

  const toggleVoice = () => {
    if (isPtt() && connected) {
      if (speaking) return;
      setMic(true);
      setStatus("listening");
      el.statusText.textContent = "Listening — speak now";
      return;
    }
    return connected || pc ? disconnect() : connect();
  };
  el.micBtn.addEventListener("click", toggleVoice);
  el.orb.addEventListener("click", () => { if (!connected && !pc) connect(); else if (isPtt()) toggleVoice(); });
  el.welcomeTalk.addEventListener("click", connect);
  el.welcomeMenu.addEventListener("click", () => { el.welcome.hidden = true; openSheet(el.menuSheet); });
  el.menuBtn.addEventListener("click", () => openSheet(el.menuSheet));
  el.billBtn.addEventListener("click", () => {
    if (state?.bill) openSheet(el.billSheet);
    else if (state?.lines.length) screenAction("get_bill", {}, "Guest asked for the bill");
    else toast("Nothing to bill yet.");
  });
  el.askBillBtn.addEventListener("click", () => el.billBtn.click());
  el.serviceBtn.addEventListener("click", () => openSheet(el.serviceSheet));
  el.serviceSheet.addEventListener("click", (e) => {
    const opt = e.target.closest("[data-service]");
    if (!opt) return;
    closeSheet(el.serviceSheet);
    screenAction("call_staff", { type: opt.dataset.service, message: opt.dataset.msg }, `Guest tapped 'Call staff': ${opt.dataset.msg}`)
      .then((r) => { if (r && !connected) toast("Someone will be with you shortly."); });
  });
  el.sendKitchenBtn.addEventListener("click", () => screenAction("confirm_order", {}, "Guest tapped 'Send to kitchen'"));
  el.sheetHandle.addEventListener("click", () => {
    const open = el.orderPanel.classList.toggle("open");
    el.sheetHandle.setAttribute("aria-expanded", String(open));
  });

  document.querySelectorAll(".sheet").forEach((sheet) =>
    sheet.addEventListener("click", (e) => { if (e.target.closest("[data-close]")) closeSheet(sheet); }));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") document.querySelectorAll(".sheet:not([hidden])").forEach(closeSheet);
  });

  // Add / remove from dish cards, menu and order lines.
  document.addEventListener("click", (e) => {
    const add = e.target.closest("[data-add]");
    if (add && !add.disabled) {
      const name = add.dataset.add;
      screenAction("add_item", { item: name, quantity: 1 }, `Guest tapped to add 1 x ${name}`)
        .then((r) => { if (r && !connected) toast(`Added ${name}`); });
      return;
    }
    const inc = e.target.closest("[data-qty-inc]"), dec = e.target.closest("[data-qty-dec]");
    if ((inc && !inc.disabled) || (dec && !dec.disabled)) {
      const name = (inc || dec).dataset[inc ? "qtyInc" : "qtyDec"];
      const current = lineFor(name)?.qty || 0;
      quantityTap(name, Math.max(0, current + (inc ? 1 : -1)));
      return;
    }
    const rm = e.target.closest("[data-remove]");
    if (rm && !rm.disabled) {
      if (!confirm(`Remove ${rm.dataset.remove} from your order?`)) return;
      screenAction("remove_item", { item: rm.dataset.remove }, `Guest removed ${rm.dataset.remove} on screen`);
    }
  });

  el.menuTabs.addEventListener("click", (e) => {
    const tab = e.target.closest(".tab");
    if (!tab) return;
    activeCategory = tab.dataset.cat === "All" ? null : tab.dataset.cat;
    el.menuSearch.value = "";
    renderMenuTabs();
    renderMenuGrid();
    el.menuGrid.scrollTop = 0;
  });
  el.menuSearch.addEventListener("input", renderMenuGrid);
  el.vegOnly.addEventListener("change", renderMenuGrid);

  el.splitMinus.addEventListener("click", () => { splitWays = Math.max(1, splitWays - 1); updateSplit(); });
  el.splitPlus.addEventListener("click", () => { splitWays = Math.min(20, splitWays + 1); updateSplit(); });
  el.payChoose.addEventListener("click", (e) => {
    const opt = e.target.closest(".pay-opt");
    if (!opt) return;
    changingPayment = false;
    const split = splitWays > 1 ? `, split ${splitWays} ways` : "";
    screenAction("set_payment_method", { method: opt.dataset.method, split_ways: splitWays }, `Guest chose to pay by ${opt.dataset.method}${split}`);
  });
  el.changePayBtn.addEventListener("click", () => { changingPayment = true; renderBill(); });
  el.paidBtn.addEventListener("click", () => screenAction("close_table", {}, "Guest confirmed the payment is done"));
  el.newTableBtn.addEventListener("click", resetForNewGuests);

  async function setLanguage(lang) {
    const r = await api(`/api/table/${TABLE}/language`, { language: lang });
    applyState(r.state);
    if (!connected) return;
    send({ type: "session.update", session: { type: "realtime", instructions: r.instructions } });
    send({ type: "conversation.item.create", item: { type: "message", role: "user", content: [{ type: "input_text", text: `[Screen] Guest switched the language to ${lang}. Reply in ${lang} from now on.` }] } });
  }
  el.langSelect.addEventListener("change", () => setLanguage(el.langSelect.value));
  el.langChips.addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) setLanguage(b.dataset.lang); });

  // Demo/testing hook: show dish cards and captions without a live voice session.
  window.MayaDemo = {
    showDishes: (names) => showDishes(names.map((n) => dishByName.get(n)).filter(Boolean)),
    say: (text) => { caption(null, "maya", text); matchDishesIn(text); },
  };

  // Live updates: the server pushes the table's state only when something changes (kitchen status,
  // staff confirming payment, kitchen messages, another device). The browser reconnects by itself.
  function applyIfChanged(s) {
    const sig = JSON.stringify(s);
    if (sig === stateSig) return;
    stateSig = sig;
    applyState(s);
  }
  const live = new EventSource(`/api/table/${TABLE}/events`);
  live.onmessage = (e) => { try { applyIfChanged(JSON.parse(e.data)); } catch (err) { console.error(err); } };

  // ---------- Start ----------
  (async () => {
    try {
      const [s] = await Promise.all([api(`/api/table/${TABLE}/state`), loadMenu()]);
      lastBillNo = s.bill ? s.bill.bill_no : null;  // don't pop the bill open on reload
      applyState(s);
      if (!s.lines.length) showWelcome();
    } catch (e) {
      console.error(e);
      toast("Couldn't load the menu. Is the server running?");
    }
  })();
})();
