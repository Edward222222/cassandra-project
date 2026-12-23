// Audit log tab (#58): every rule decision and operator action, filtered, paged and exported.
"use strict";
(() => {
  const { el, api, fmtTime } = window.Cassandra;
  const CHIP = { "hold node": ["#0f3d3a", "#2ee6d6"], "request cooling": ["#142c55", "#6aa8ff"], flag: ["#4a3110", "#ffa733"] };
  const sec = document.getElementById("tab-audit");
  const f = { source: "all", action: "", trigger: "", node: "", rack: "", q: "" };
  let data = null, entries = [], selected = null, jobs = [], older = null;

  const query = (extra = {}) => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries({ ...f, ...extra })) if (v !== "" && v !== null && v !== undefined) p.set(k, v);
    return p.toString();
  };
  const when = (iso) => fmtTime(iso, { day: "numeric", month: "short" });

  function stat(label, value, sub, color) {
    return el("div", { class: "card" }, el("p", { class: "lab" }, label), el("p", { class: "big", style: color ? `color:${color}` : null }, value), sub ? el("p", { class: "note", style: "margin-top:4px" }, sub) : null);
  }
  function field(label, control) {
    return el("label", { style: "display:flex;flex-direction:column;gap:4px;font-size:12px;color:#a3b8cf" }, label, control);
  }
  function select(key, options) {
    const s = el("select", { style: "background:#0a1628;border:1px solid #24456a;border-radius:7px;padding:8px;font-size:13px" },
      options.map(([v, t]) => el("option", { value: v, selected: f[key] === v ? true : null }, t)));
    s.addEventListener("change", () => { f[key] = s.value; refresh(); });
    return s;
  }
  function input(key, placeholder, type = "text", width = "100px") {
    const i = el("input", { type, value: f[key], placeholder, style: `width:${width};background:#0a1628;border:1px solid #24456a;border-radius:7px;padding:8px;font-size:13px` });
    i.addEventListener("change", () => { f[key] = i.value.trim(); refresh(); });
    return i;
  }

  function filters() {
    const clear = el("button", { class: "btn ghost" }, "Clear filters");
    clear.addEventListener("click", () => { Object.assign(f, { source: "all", action: "", trigger: "", node: "", rack: "", q: "" }); history.replaceState(null, "", "#audit"); refresh(); });
    return el("section", { class: "card", style: "display:flex;flex-wrap:wrap;gap:12px;align-items:end;margin-bottom:16px" },
      field("Entry", select("source", [["all", "All entries"], ["rules", "Rule decisions"], ["operators", "Operator actions"]])),
      field("Action", select("action", [["", "Any"], ["hold node", "hold node"], ["request cooling", "request cooling"], ["flag", "flag"]])),
      field("Trigger", select("trigger", [["", "Any"], ["warning", "warning"], ["job start", "job start"], ["warning and job start", "warning and job start"]])),
      field("Node", input("node", "0–979", "number")), field("Rack", input("rack", "0–48", "number")),
      el("label", { style: "display:flex;flex-direction:column;gap:4px;font-size:12px;color:#a3b8cf;flex:1 1 200px" }, "Search reason or detail", input("q", "e.g. cool-down, budget, acknowledged", "search", "100%")),
      clear);
  }

  function row(e) {
    const checks = e.checks ? Object.values(e.checks) : [];
    const c = CHIP[e.action] || ["#22324a", "#cfe0f5"];
    const tr = el("tr", { style: `cursor:pointer${selected === e ? ";background:#16304f" : ""}` },
      el("td", { style: "white-space:nowrap" }, when(e.time)), el("td", {}, e.actor),
      el("td", {}, el("span", { class: "chiptag", style: `background:${c[0]};color:${c[1]}` }, e.action)),
      el("td", { style: "text-align:right" }, e.node === null || e.node === undefined ? "–" : el("a", { href: `#live?node=${e.node}` }, e.node)),
      el("td", { style: "text-align:right" }, e.rack ?? "–"), el("td", {}, e.trigger || "–"),
      el("td", { class: "small", style: "font-size:12px" }, e.reason),
      el("td", { style: "text-align:right" }, checks.length ? `${checks.filter((x) => x.passed).length} / ${checks.length}` : "–"));
    tr.addEventListener("click", () => { selected = e; render(); });
    return tr;
  }

  function detail() {
    const e = selected;
    if (!e) return el("section", { class: "card", style: "flex:1 1 480px" }, el("h2", { class: "h2" }, "Entry detail"), el("p", { class: "small", style: "font-size:13px" }, "Select an entry to see its checks and the limits in force."));
    const body = [el("p", { style: "margin:0 0 8px;font-size:13px" }, e.reason)];
    if (e.checks) body.push(el("ul", { style: "list-style:none;padding:0;margin:0 0 10px;font-size:13px" },
      Object.entries(e.checks).map(([k, c]) => el("li", { style: "padding:3px 0" }, el("span", { style: `color:${c.passed ? "#2ee6d6" : "#ff9aa4"};font-weight:700` }, c.passed ? "✓ " : "× "), el("b", {}, k), `: `, el("span", { class: "small", style: "font-size:12px" }, c.detail)))));
    if (e.limits) body.push(el("p", { class: "lab" }, "Limits at decision time"),
      el("p", { style: "margin:0 0 10px;font-size:12px;font-family:ui-monospace,monospace;line-height:1.6" }, Object.entries(e.limits).map(([k, v]) => `${k} ${Array.isArray(v) ? (v.length ? v.join(",") : "none") : v}`).join(" · ")));
    if (e.real_time) body.push(el("p", { class: "small" }, `Recorded ${new Date(e.real_time).toISOString().replace("T", " ").slice(0, 19)} UTC (wall clock)`));
    return el("section", { class: "card", style: "flex:1 1 480px" }, el("h2", { class: "h2" }, `Entry detail · ${when(e.time)} · ${e.action}${e.node !== null && e.node !== undefined ? ` node ${e.node}` : ""}`), body);
  }

  function delayed() {
    const rows = jobs.length ? jobs.map((j) => el("tr", {}, el("td", {}, j.job ? j.job.job : "–"),
      el("td", { style: "text-align:right" }, el("a", { href: `#live?node=${j.node}` }, j.node)), el("td", { style: "white-space:nowrap" }, when(j.held_at)),
      el("td", { style: "white-space:nowrap" }, when(j.start)), el("td", { style: "text-align:right" }, j.job ? j.job.nodes : "–"),
      el("td", { style: "text-align:right" }, j.job?.qos ?? "–"), el("td", { style: "text-align:right" }, `${j.wait_min} min`)))
      : [el("tr", {}, el("td", { colspan: 7, class: "small" }, "No jobs delayed in the last 7 days."))];
    return el("section", { class: "card", style: "flex:1 1 480px" }, el("h2", { class: "h2" }, "Delayed jobs · latest"),
      el("table", { class: "t" }, el("thead", {}, el("tr", {}, ["Job", "Node", "Held at", "Job start", "Nodes", "QoS", "Wait"].map((h, i) => el("th", { style: [1, 4, 5, 6].includes(i) ? "text-align:right" : null }, h)))), el("tbody", {}, rows)),
      el("p", { class: "note" }, "IDs pseudonymised · waits are upper bounds."));
  }

  async function refresh() {
    try {
      [data, jobs] = await Promise.all([api(`/api/audit?${query({ limit: 50 })}`), api("/api/delayed-jobs?limit=10")]);
      entries = data.entries; older = data.next_before; selected = selected && entries.find((e) => e.minute === selected.minute && e.action === selected.action && e.node === selected.node) || null;
      render();
    } catch (e) { console.error(e); sec.replaceChildren(el("div", { class: "placeholder" }, "Could not load the audit log.")); }
  }

  async function loadOlder() {
    const page = await api(`/api/audit?${query({ limit: 50, before: older })}`);
    entries = entries.concat(page.entries); older = page.next_before; render();
  }

  function render() {
    if (!data) return;
    const c = data.counts, total = Object.values(c).reduce((a, b) => a + b, 0);
    const more = el("button", { class: "btn ghost", style: "margin-top:10px" }, "Load older entries");
    more.addEventListener("click", loadOlder);
    sec.replaceChildren(
      el("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:end;gap:10px;margin-bottom:16px" },
        el("div", {}, el("h1", { style: "margin:0;font-size:24px" }, "Audit log"),
          el("div", { class: "small", style: "font-size:13px" }, "Decisions, overrides, limit changes and alert handling · append-only")),
        el("a", { class: "btn ghost", href: `/api/audit.csv?${query()}`, style: "text-decoration:none" }, "Export CSV")),
      el("div", { class: "grid", style: "grid-template-columns:repeat(5,minmax(0,1fr));margin-bottom:16px" },
        stat("Decisions", total.toLocaleString("en-GB"), "since 11 Jan"), stat("Holds", (c["hold node"] || 0).toLocaleString("en-GB"), null, "#2ee6d6"),
        stat("Cooling requests", (c["request cooling"] || 0).toLocaleString("en-GB"), null, "#6aa8ff"), stat("Flags", (c.flag || 0).toLocaleString("en-GB"), "blocked by limits", "#ffa733"),
        stat("Operator actions", data.operator_actions.toLocaleString("en-GB"), "acknowledgements, overrides, changes")),
      filters(),
      el("section", { class: "card", style: "margin-bottom:16px" }, el("div", { style: "overflow-x:auto" },
        el("table", { class: "t", style: "min-width:980px" }, el("thead", {}, el("tr", {}, ["Time", "Actor", "Action", "Node", "Rack", "Trigger", "Reason", "Checks"].map((h, i) => el("th", { style: [3, 4, 7].includes(i) ? "text-align:right" : null }, h)))),
          el("tbody", {}, entries.length ? entries.map(row) : el("tr", {}, el("td", { colspan: 8, class: "small" }, "No entries match these filters."))))),
        older !== null ? more : null),
      el("div", { style: "display:flex;flex-wrap:wrap;gap:16px" }, detail(), delayed()));
  }

  window.Cassandra.tab("audit", {
    open(params) { for (const k of Object.keys(f)) if (params.has(k)) f[k] = params.get(k); },
    refresh, render,
  });
})();
