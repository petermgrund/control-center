// Control Center — Archive Observatory UI.
// Data-driven: everything renders from GET /api/jobs, so adding a job is a
// pure backend/registry change. Keeps the existing API + SSE contract.

const CATEGORY_META = {
  "gramps-sync": { label: "Gramps · Sync", order: 1 },
  "gramps-link": { label: "Gramps · Tools", order: 2 },
};
const cards = {};
let revealIndex = 0;

// --- bootstrap -------------------------------------------------------------
async function init() {
  startClock();
  document.getElementById("foot-host").textContent = location.host;
  let jobs;
  try {
    jobs = await (await fetch("/api/jobs")).json();
  } catch (e) {
    document.getElementById("stations").innerHTML =
      `<p class="console__empty" style="padding:24px">Could not reach the control-center API: ${e}</p>`;
    return;
  }
  buildStations(jobs);
  updateReadouts();
  for (const [id, cfg] of Object.entries(jobs)) {
    if (cfg.executor === "link") continue;
    if (cfg.running) attachStream(id);
    else if (cfg.has_log) attachStream(id, { replay: true });
  }
}

function buildStations(jobs) {
  const groups = {};
  for (const [id, cfg] of Object.entries(jobs)) {
    (groups[cfg.category] ||= []).push([id, cfg]);
  }
  const ordered = Object.keys(groups).sort(
    (a, b) => (CATEGORY_META[a]?.order ?? 99) - (CATEGORY_META[b]?.order ?? 99)
  );
  const stations = document.getElementById("stations");
  for (const cat of ordered) {
    const sec = document.getElementById("section-tpl").content.cloneNode(true);
    sec.querySelector(".station__title").textContent =
      CATEGORY_META[cat]?.label ?? prettyCategory(cat);
    const items = groups[cat];
    sec.querySelector(".station__count").textContent =
      `${items.length} ${items.length === 1 ? "module" : "modules"}`;
    const grid = sec.querySelector(".station__grid");
    for (const [id, cfg] of items) grid.appendChild(renderModule(id, cfg));
    stations.appendChild(sec);
  }
}

function prettyCategory(cat) {
  return (cat || "other").replace(/[-_]/g, " · ").replace(/\b\w/g, (c) => c.toUpperCase());
}

// --- module rendering ------------------------------------------------------
function renderModule(id, cfg) {
  const node = document.getElementById("card-tpl").content.cloneNode(true);
  const el = node.querySelector(".module");
  el.style.animationDelay = `${revealIndex++ * 60}ms`;

  el.querySelector(".module__title").textContent = cfg.label;
  el.querySelector(".module__tag").textContent = cfg.executor === "link" ? "link-out" : cfg.executor;
  const desc = el.querySelector(".module__desc");
  if (cfg.description) desc.textContent = cfg.description; else desc.remove();

  const runBtn = el.querySelector(".btn--run");
  const cancelBtn = el.querySelector(".btn--cancel");
  const openLink = el.querySelector(".btn--open");
  const console_ = el.querySelector(".console");

  const card = {
    id, cfg, el,
    lamp: el.querySelector(".lamp"),
    statusEl: el.querySelector(".module__status"),
    metaEl: el.querySelector(".module__meta"),
    runBtn, cancelBtn,
    console: console_,
    body: el.querySelector(".console__body"),
    search: el.querySelector(".console__search"),
    lines: [], filter: "", autoscroll: true, es: null,
  };
  cards[id] = card;

  // Link-out tile (face linker GUI): no controls, just Open.
  if (cfg.executor === "link") {
    el.querySelector(".module__controls").remove();
    runBtn.remove();
    console_.remove();
    openLink.hidden = false;
    if (cfg.link) openLink.href = cfg.link;
    else { openLink.textContent = "not configured"; openLink.classList.add("btn--cancel"); openLink.removeAttribute("href"); }
    setStatusFromLast(card);
    return node;
  }

  const controls = el.querySelector(".module__controls");
  for (const p of cfg.params) controls.appendChild(renderControl(id, p));

  runBtn.onclick = () => startJob(id);
  cancelBtn.onclick = () => cancelJob(id);
  wireConsole(card);
  setStatusFromLast(card);
  return node;
}

function renderControl(jobId, p) {
  const eid = `${jobId}-${p.name}`;
  if (p.type === "select" || p.type === "int") {
    const wrap = document.createElement("label");
    wrap.className = "ctl ctl--field";
    wrap.innerHTML = `<span class="ctl__label">${p.label}</span>`;
    let field;
    if (p.type === "select") {
      field = document.createElement("select");
      for (const opt of p.options) {
        const o = document.createElement("option");
        o.value = opt; o.textContent = opt;
        if (opt === p.default) o.selected = true;
        field.appendChild(o);
      }
    } else {
      field = document.createElement("input");
      field.type = "number"; field.className = "num"; field.value = p.default ?? 0;
    }
    field.id = eid;
    wrap.appendChild(field);
    return wrap;
  }
  // bool -> toggle switch
  const wrap = document.createElement("label");
  wrap.className = "ctl";
  wrap.innerHTML =
    `<input type="checkbox" id="${eid}" ${p.default ? "checked" : ""}>` +
    `<span class="switch"></span><span class="ctl__label">${p.label}</span>`;
  return wrap;
}

function collectFlags(card) {
  const out = {};
  for (const p of card.cfg.params) {
    const el = document.getElementById(`${card.id}-${p.name}`);
    if (!el) continue;
    if (p.type === "select") out[p.name] = el.value;
    else if (p.type === "int") out[p.name] = parseInt(el.value || "0", 10);
    else out[p.name] = el.checked;
  }
  return out;
}

// --- run lifecycle ---------------------------------------------------------
async function startJob(id) {
  const card = cards[id];
  card.lines = [];
  renderConsole(card);
  card.console.hidden = false;
  setRunning(card);
  try {
    const res = await fetch(`/api/jobs/${id}/start`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ flags: collectFlags(card) }),
    });
    if (!res.ok) {
      appendLine(card, `!! ${await res.text()}`);
      setFinished(card, -1);
      return;
    }
    attachStream(id);
  } catch (e) {
    appendLine(card, `!! ${e}`);
    setFinished(card, -1);
  }
}

async function cancelJob(id) {
  await fetch(`/api/jobs/${id}/cancel`, { method: "POST" });
}

function attachStream(id, { replay = false } = {}) {
  const card = cards[id];
  if (card.es) card.es.close();
  card.console.hidden = false;
  if (!replay) setRunning(card);
  const es = new EventSource(`/api/jobs/${id}/stream`);
  card.es = es;
  es.onmessage = (e) => appendLine(card, e.data);
  es.addEventListener("done", (e) => {
    setFinished(card, parseInt(e.data, 10));
    es.close(); card.es = null;
  });
  es.addEventListener("idle", () => { es.close(); card.es = null; });
  es.onerror = () => { es.close(); card.es = null; };
}

// --- console ---------------------------------------------------------------
function wireConsole(card) {
  card.console.querySelector(".console__name").textContent = `${card.id} · console`;
  card.console.querySelectorAll(".ctool").forEach((btn) => {
    btn.addEventListener("click", () => consoleAction(card, btn));
  });
  card.search.addEventListener("input", () => {
    card.filter = card.search.value.trim().toLowerCase();
    renderConsole(card);
  });
}

function consoleAction(card, btn) {
  const act = btn.dataset.act;
  if (act === "autoscroll") {
    card.autoscroll = !card.autoscroll;
    btn.classList.toggle("is-on", card.autoscroll);
    btn.title = `Auto-scroll (${card.autoscroll ? "on" : "off"})`;
    if (card.autoscroll) card.body.scrollTop = card.body.scrollHeight;
  } else if (act === "search") {
    const show = card.search.hasAttribute("hidden");
    if (show) { card.search.removeAttribute("hidden"); card.search.focus(); btn.classList.add("is-on"); }
    else { card.search.setAttribute("hidden", ""); card.search.value = ""; card.filter = ""; btn.classList.remove("is-on"); renderConsole(card); }
  } else if (act === "copy") {
    navigator.clipboard?.writeText(card.lines.join("\n")).then(() => flash(btn, "✓"));
  } else if (act === "clear") {
    card.lines = []; renderConsole(card);
  } else if (act === "expand") {
    const on = card.console.classList.toggle("console--expanded");
    btn.classList.toggle("is-on", on);
    if (on) card.console.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

function flash(btn, glyph) {
  const prev = btn.textContent;
  btn.textContent = glyph; btn.classList.add("is-on");
  setTimeout(() => { btn.textContent = prev; btn.classList.remove("is-on"); }, 900);
}

function appendLine(card, text) {
  card.lines.push(text);
  if (card.body.querySelector(".console__empty")) card.body.innerHTML = "";
  if (!card.filter || text.toLowerCase().includes(card.filter)) {
    card.body.appendChild(lineEl(text));
    if (card.autoscroll) card.body.scrollTop = card.body.scrollHeight;
  }
}

function renderConsole(card) {
  card.body.innerHTML = "";
  const shown = card.filter
    ? card.lines.filter((l) => l.toLowerCase().includes(card.filter))
    : card.lines;
  if (!shown.length) {
    const span = document.createElement("span");
    span.className = "console__empty";
    span.textContent = card.filter ? "no matching lines" : "no output yet";
    card.body.appendChild(span);
    return;
  }
  const frag = document.createDocumentFragment();
  for (const l of shown) frag.appendChild(lineEl(l));
  card.body.appendChild(frag);
  if (card.autoscroll) card.body.scrollTop = card.body.scrollHeight;
}

function lineEl(text) {
  const span = document.createElement("span");
  span.className = `ln ${lineClass(text)}`;
  span.textContent = text;
  return span;
}

function lineClass(t) {
  if (t.startsWith("$ ")) return "ln--cmd";
  if (/(^!!|\bERROR\b|\bfailed\b|\berror\b)/.test(t)) return "ln--err";
  if (/\bWARN/i.test(t)) return "ln--warn";
  if (/\bSKIP\b/.test(t)) return "ln--mute";
  if (/(\bcreated\b|exit code: 0\b|done ✓)/.test(t)) return "ln--ok";
  if (t.startsWith("---") || t.startsWith("-> ") || t.startsWith("<- ")) return "ln--meta";
  return "";
}

// --- status / lamp ---------------------------------------------------------
function setRunning(card) {
  card.runBtn && (card.runBtn.disabled = true);
  card.cancelBtn.hidden = false;
  card.lamp.dataset.state = "running";
  card.statusEl.dataset.state = "running";
  card.statusEl.textContent = "RUNNING";
  updateReadouts();
}

function setFinished(card, exitCode) {
  card.runBtn && (card.runBtn.disabled = false);
  card.cancelBtn.hidden = true;
  const ok = exitCode === 0;
  card.lamp.dataset.state = ok ? "ok" : "error";
  card.statusEl.dataset.state = ok ? "ok" : "error";
  card.statusEl.textContent = ok ? "DONE" : `FAILED · ${exitCode}`;
  card.metaEl.textContent = `last · ${ok ? "ok" : "error"} · just now`;
  updateReadouts();
}

function setStatusFromLast(card) {
  const { last_status, last_started, last_exit_code, running } = card.cfg;
  if (running) { card.lamp.dataset.state = "running"; card.statusEl.dataset.state = "running"; card.statusEl.textContent = "RUNNING"; if (card.cancelBtn) card.cancelBtn.hidden = false; if (card.runBtn) card.runBtn.disabled = true; return; }
  if (last_status == null) { card.statusEl.textContent = "IDLE"; if (card.metaEl) card.metaEl.textContent = "never run"; return; }
  const ok = last_exit_code === 0;
  card.lamp.dataset.state = ok ? "ok" : "error";
  card.statusEl.dataset.state = ok ? "ok" : "error";
  card.statusEl.textContent = ok ? "DONE" : "FAILED";
  if (card.metaEl) card.metaEl.textContent = `last · ${last_status} · ${relTime(last_started)}`;
}

// --- readouts + clock ------------------------------------------------------
function updateReadouts() {
  const list = Object.values(cards).filter((c) => c.cfg.executor !== "link");
  const running = list.filter((c) => c.lamp.dataset.state === "running").length;
  document.getElementById("ro-total").textContent = list.length;
  const ro = document.getElementById("ro-running");
  ro.textContent = running;
  ro.classList.toggle("is-live", running > 0);
  const lastTs = Math.max(0, ...list.map((c) => c.cfg.last_started || 0));
  document.getElementById("ro-last").textContent = lastTs ? relTime(lastTs) : "—";
}

function relTime(epochSeconds) {
  if (!epochSeconds) return "—";
  const s = Math.max(0, Date.now() / 1000 - epochSeconds);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

function startClock() {
  const el = document.getElementById("ro-clock");
  const tick = () => {
    el.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  };
  tick();
  setInterval(tick, 1000);
}

init();
