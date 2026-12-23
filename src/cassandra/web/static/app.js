// Cassandra app shell (#129): top bar, tabs, live clock and status, fallback banner,
// alert inbox, search and user settings. Each tab registers itself with Cassandra.tab().
"use strict";

const POLL_MS = 20000;
const TAB_IDS = ["live", "fleet", "history", "audit", "controls", "facility", "hall", "model"];
const MODES = { monitor: "Monitor only", advisory: "Advisory", automatic: "Automatic within limits" };

const $ = (id) => document.getElementById(id);

// Build elements without innerHTML, so text from the server is never run as markup.
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined) e.append(k.nodeType ? k : String(k));
  return e;
}

// ---- settings, kept in this browser only --------------------------------------------
const settings = { tz: "UTC", units: "C", cb: false };
try { Object.assign(settings, JSON.parse(localStorage.getItem("cassandra.settings") || "{}")); } catch (_) { /* private mode */ }
function saveSettings() {
  try { localStorage.setItem("cassandra.settings", JSON.stringify(settings)); } catch (_) { /* ignore */ }
  document.documentElement.classList.toggle("cb", settings.cb);
  render();
}

function fmtTemp(c, digits = 1) {
  if (c === null || c === undefined) return "–";
  return settings.units === "F" ? `${(c * 9 / 5 + 32).toFixed(digits)} °F` : `${c.toFixed(digits)} °C`;
}
function fmtTime(iso, opts = {}) {
  if (!iso) return "–";
  return new Intl.DateTimeFormat("en-GB", { timeZone: settings.tz, hour: "2-digit", minute: "2-digit", ...opts }).format(new Date(iso));
}
function tzLabel() { return settings.tz === "UTC" ? "UTC" : "CET"; }

// ---- data ---------------------------------------------------------------------------
async function api(path, options) {
  const r = await fetch(path, options);
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

// POST or DELETE; throws the server's reason (e.g. "no longer within limits: ...").
async function send(path, method = "POST", body) {
  const r = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    const why = d.detail?.problems || d.detail || r.statusText;
    throw new Error(Array.isArray(why) ? why.map((x) => x.msg || x).join("; ") : String(why));
  }
  return r.json();
}

// A button that asks for a reason inline before acting: label, placeholder, run(reason).
function reasonButton(label, placeholder, run, attrs = {}) {
  const box = el("span", { style: "display:flex;gap:6px;flex-wrap:wrap;align-items:center;flex:1" });
  const start = el("button", { class: "btn ghost", ...attrs }, label);
  const closed = () => box.replaceChildren(start);
  start.addEventListener("click", () => {
    const why = el("input", { placeholder, "aria-label": `Reason: ${label}`, style: "flex:1 1 140px;min-width:0;background:#0a1628;border:1px solid #24456a;border-radius:7px;padding:7px;font-size:13px" });
    const ok = el("button", { class: "btn", style: "padding:6px 10px;font-size:12px" }, "Confirm");
    const no = el("button", { class: "btn ghost", style: "padding:6px 10px;font-size:12px" }, "Cancel");
    const err = el("span", { role: "alert", style: "flex-basis:100%;font-size:12px;color:#ffb3bb" });
    const go = async () => {
      if (why.value.trim().length < 3) { err.textContent = "Give a reason (it goes in the audit log)."; return; }
      ok.disabled = true;
      try { await run(why.value.trim()); } catch (e) { err.textContent = e.message; ok.disabled = false; }
    };
    ok.addEventListener("click", go);
    why.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); if (e.key === "Escape") closed(); });
    no.addEventListener("click", closed);
    box.replaceChildren(why, ok, no, err);
    why.focus();
  });
  closed();
  return box;
}

const state = { status: null, polledAt: 0, alerts: [], filter: "open", tab: "live" };
const tabs = {};          // id -> { render(status), refresh() }

async function poll() {
  try {
    state.status = await api("/api/status");
    state.polledAt = Date.now();
    state.alerts = (await api("/api/alerts")).alerts;
    render();
    const t = tabs[state.tab];
    if (t && t.refresh) t.refresh();
  } catch (e) {
    $("clock-sub").textContent = "Cannot reach the server; retrying";
  }
}

// ---- rendering ----------------------------------------------------------------------
function tick() {
  const s = state.status;
  if (!s) return;
  // the clock moves on in real time between polls
  const t = new Date(new Date(s.time).getTime() + (s.state === "live" ? Date.now() - state.polledAt : 0));
  $("clock-time").textContent = new Intl.DateTimeFormat("en-GB", {
    timeZone: settings.tz, weekday: "short", day: "numeric", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(t) + " " + tzLabel();
}

function render() {
  const s = state.status;
  if (!s) return;
  tick();
  const badge = $("live-badge");
  badge.className = "badge " + (s.state !== "live" ? "ended" : s.feed === "down" ? "down" : "live");
  $("live-text").textContent = s.state !== "live" ? "NO DATA" : s.feed === "down" ? "FEED DOWN" : "LIVE";
  $("clock-sub").textContent = s.last_reading
    ? `Last reading ${fmtTime(s.last_reading, s.state === "end_of_data" ? { day: "numeric", month: "short" } : undefined)} · refreshes every 20 s`
    : "No readings yet · refreshes every 20 s";
  $("hot-count").textContent = s.hot_nodes;
  $("mode-chip").textContent = MODES[s.mode] || s.mode;

  const banner = $("banner");
  banner.hidden = !s.fallback;
  banner.textContent = s.fallback || "";

  const screen = $("screen");
  screen.hidden = s.state === "live";
  if (s.state === "end_of_data") {
    $("screen-title").textContent = "End of data";
    $("screen-text").textContent = "Telemetry for Marconi100 ends on 31 March 2022. There are no newer readings to show.";
  } else if (s.state === "before_data") {
    $("screen-title").textContent = "No data yet";
    $("screen-text").textContent = "Telemetry for this period has not arrived.";
  }
  if (s.pack && s.state !== "live") {
    const day = { day: "numeric", month: "short", year: "numeric" };
    $("screen-text").textContent = `This demo data covers ${fmtTime(s.pack.start, day)} to ${fmtTime(s.pack.stop, day)}. Restart the app with CASSANDRA_CLOCK set to a time in that window.`;
  }

  const open = state.alerts.filter((a) => a.status === "open").length;
  $("inbox-count").hidden = open === 0;
  $("inbox-count").textContent = open;
  if (!$("inbox").hidden) renderAlerts();
  const t = tabs[state.tab];
  if (t && t.render) t.render(s);
}

// ---- tabs ---------------------------------------------------------------------------
function show(hash) {
  const [id, query] = (hash || "#live").slice(1).split("?");
  state.tab = TAB_IDS.includes(id) ? id : "live";
  for (const t of TAB_IDS) {
    $(`tab-${t}`).classList.toggle("on", t === state.tab);
    const a = document.querySelector(`.tabs a[data-tab="${t}"]`);
    if (t === state.tab) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  const sec = $(`tab-${state.tab}`);
  document.title = `${sec.dataset.title} · Cassandra`;
  const t = tabs[state.tab];
  if (t) { if (t.open) t.open(new URLSearchParams(query || "")); if (t.refresh) t.refresh(); }
  else if (!sec.firstChild) sec.append(el("div", { class: "placeholder" }, `${sec.dataset.title} is being built.`));
}
window.addEventListener("hashchange", () => show(location.hash));

// ---- alert inbox --------------------------------------------------------------------
function renderAlerts() {
  const list = $("alert-list");
  const shown = state.alerts.filter((a) => state.filter === "all" || a.status === "open");
  list.replaceChildren(...(shown.length ? shown.map(alertItem)
    : [el("li", {}, el("p", { class: "small" }, state.filter === "open" ? "No open alerts." : "No nodes warning now."))]));
}

function duration(min) {
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60), m = min % 60;
  return h < 48 ? `${h} h${m ? ` ${m} min` : ""}` : `${Math.floor(h / 24)} days ${h % 24} h`;
}

function alertItem(a) {
  const act = (action, label, extra = "") => el("button", {
    onclick: async () => { await api(`/api/alerts/${a.node}/${a.start_minute}/${action}${extra}`, { method: "POST" }); poll(); },
  }, label);
  const acts = a.status === "open"
    ? [act("acknowledge", "Acknowledge"), act("assign", "Assign to me"), act("snooze", "Snooze 30 min", "?minutes=30")]
    : [act("reopen", "Reopen")];
  const since = a.minutes >= 600 ? fmtTime(a.since, { weekday: "short" }) : fmtTime(a.since);
  return el("li", { class: a.status },
    el("div", { class: "head" },
      el("span", {}, el("span", { class: `kind ${a.kind}` }, a.kind === "hot" ? "Hot" : "Warning"), " ",
        el("b", {}, el("a", { href: `#live?node=${a.node}` }, `Node ${a.node}`), ` · rack ${a.rack}`)),
      el("span", { class: "small" }, `${a.status}${a.assignee ? " · " + a.assignee : ""}`)),
    el("div", {}, `${fmtTemp(a.temp)} · P(≥75 °C, 15 min) ${a.probability.toFixed(2)}`),
    el("div", { class: "small" }, `For ${duration(a.minutes)}, since ${since}`),
    a.action ? el("div", { class: "small" }, `${fmtTime(a.action_time)} ${a.action}: ${a.reason}`)
      : el("div", { class: "small" }, "No action taken"),
    el("div", { class: "acts" }, acts));
}

$("inbox-open").addEventListener("click", () => { $("inbox").hidden = false; renderAlerts(); $("inbox-close").focus(); });
$("inbox-close").addEventListener("click", () => { $("inbox").hidden = true; $("inbox-open").focus(); });
document.querySelectorAll("#inbox .seg button").forEach((b) => b.addEventListener("click", () => {
  state.filter = b.dataset.filter;
  document.querySelectorAll("#inbox .seg button").forEach((x) => x.setAttribute("aria-pressed", x === b));
  renderAlerts();
}));

// ---- search -------------------------------------------------------------------------
function openSearch() { $("search").hidden = false; $("search-input").value = ""; $("search-input").focus(); }
function closeSearch() { $("search").hidden = true; }
$("search-open").addEventListener("click", openSearch);
$("search").addEventListener("click", (e) => { if (e.target === $("search")) closeSearch(); });
$("search-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = $("search-input").value.trim().toLowerCase();
  const rack = q.match(/^rack\s*(\d+)$/);
  const node = q.match(/^(?:node\s*)?(\d+)$/);
  if (rack && +rack[1] < 49) { location.hash = `#fleet?rack=${+rack[1]}`; closeSearch(); }
  else if (node && +node[1] < 980) { location.hash = `#live?node=${+node[1]}`; closeSearch(); }
  else $("search-hint").textContent = "No match: try a node 0–979 or rack 0–48.";
});

// ---- user settings ------------------------------------------------------------------
$("user-open").addEventListener("click", () => { $("user-menu").hidden = !$("user-menu").hidden; });
$("set-tz").value = settings.tz; $("set-units").value = settings.units; $("set-cb").checked = settings.cb;
$("set-tz").addEventListener("change", (e) => { settings.tz = e.target.value; saveSettings(); });
$("set-units").addEventListener("change", (e) => { settings.units = e.target.value; saveSettings(); });
$("set-cb").addEventListener("change", (e) => { settings.cb = e.target.checked; saveSettings(); });

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openSearch(); }
  if (e.key === "Escape") { closeSearch(); $("inbox").hidden = true; $("user-menu").hidden = true; }
});

// ---- for the tabs ---------------------------------------------------------------------
window.Cassandra = {
  el, api, send, reasonButton, fmtTemp, fmtTime, settings, state,
  tab(id, impl) { tabs[id] = impl; if (state.tab === id) show(location.hash); },
};

document.documentElement.classList.toggle("cb", settings.cb);
show(location.hash);
poll();
setInterval(poll, POLL_MS);
setInterval(tick, 1000);
