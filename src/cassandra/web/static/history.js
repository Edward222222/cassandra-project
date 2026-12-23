// History tab (#130): what happened since deployment and what Cassandra did, plus reports.
"use strict";
(() => {
  const { el, api, fmtTime } = window.Cassandra;
  const { svg, barChart } = window.Charts;
  const C = { cyan: "#2ee6d6", orange: "#ffa733", red: "#ff5d6c", blue: "#6aa8ff", slate: "#7f93ad" };
  const RESP = [["acted", "actioned", C.cyan], ["flagged", "flagged", C.orange], ["warned", "warned, no action", C.slate], ["missed", "missed", C.red]];
  const PERIODS = [["all", "Since deployment"], ["7d", "Last 7 days"], ["today", "Today"]];
  const sec = document.getElementById("tab-history");
  let period = "all", data = null;

  const pct = (a, b) => (b ? `${(100 * a / b).toFixed(1)}%` : "–");
  const num = (v) => (v === null || v === undefined ? "–" : Math.round(v).toLocaleString("en-GB"));
  const share = (v) => (v === null || v === undefined ? "–" : `${(100 * v).toFixed(1)}%`);

  function stat(label, value, sub, color) {
    return el("div", { class: "card" }, el("p", { class: "lab" }, label), el("p", { class: "big", style: color ? `color:${color}` : null }, value), sub ? el("p", { class: "note", style: "margin-top:4px" }, sub) : null);
  }
  function legend(items) {
    return el("div", { style: "display:flex;flex-wrap:wrap;gap:14px;font-size:12px;color:#a3b8cf" },
      items.map(([t, c]) => el("span", { style: "display:flex;align-items:center;gap:6px" }, el("span", { style: `width:12px;height:10px;border-radius:2px;background:${c}` }), t)));
  }
  function card(title, body, extra, flex = "1 1 420px") {
    return el("section", { class: "card", style: `flex:${flex}` }, el("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px" }, el("h2", { class: "h2" }, title), extra || null), body);
  }

  function header() {
    const seg = el("div", { role: "group", class: "seg", "aria-label": "Period" }, PERIODS.map(([k, t]) => {
      const b = el("button", { "aria-pressed": k === period ? "true" : "false" }, t);
      b.addEventListener("click", () => { period = k; refresh(); });
      return b;
    }));
    const print = el("button", { class: "btn ghost" }, "Print / save as PDF");
    print.addEventListener("click", () => window.print());
    return el("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:end;gap:10px;margin-bottom:16px" },
      el("div", {}, el("h1", { style: "margin:0;font-size:24px" }, "Summary"),
        el("div", { class: "small", style: "font-size:13px" }, `${fmtTime(data.from, { day: "numeric", month: "short", year: "numeric" })} – now (${(data.total.minutes / 1440).toFixed(1)} days)`)),
      el("div", { style: "display:flex;gap:8px;flex-wrap:wrap;align-items:center" }, seg,
        el("a", { class: "btn ghost", href: `/api/history.csv?period=${period}`, style: "text-decoration:none" }, "Export CSV"), print));
  }

  function cards() {
    const T = data.total, ev = T.events, r = T.responses;
    return el("div", { class: "grid", style: "grid-template-columns:repeat(8,minmax(0,1fr));margin-bottom:16px" },
      stat("75 °C events", num(ev), "≥10 min below before crossing"),
      stat("Actioned in advance", pct(r.acted, ev), `${num(r.acted)} · hold or cooling ≤15 min prior`, C.cyan),
      stat("Flagged only", num(r.flagged), "blocked by limits", C.orange),
      stat("Warned, no action", num(r.warned), "no action ≤15 min prior", C.slate),
      stat("Missed", num(r.missed), `${pct(r.missed, ev)} · no warning`, C.red),
      stat("Jobs delayed", num(T.jobs_waited), `${pct(T.jobs_waited, T.job_starts)} of ${num(T.job_starts)} starts · upper bound`),
      stat("Hold time", `${num(T.node_hours_held)} h`, "node-hours"),
      stat("GPU clock reduced", pct(T.gpu_reduced_min, T.gpu_busy_min), `of busy GPU time Ganglia reported (${num(T.gpu_busy_min / 60)} GPU-h)`));
  }

  function perDay() {
    const labels = data.days.map((d) => d.date.slice(5).replace("-", "/"));
    const every = Math.max(1, Math.ceil(labels.length / 16));
    return el("div", { style: "display:flex;flex-wrap:wrap;gap:16px;margin-bottom:16px" },
      card("Events per day by response", barChart({ labels, every, stacked: true, width: 680, height: 220, aria: "Events per day by response",
        series: RESP.map(([k, name, color]) => ({ name, color, values: data.days.map((d) => d.responses[k]) })) }), legend(RESP.map(([, t, c]) => [t, c])), "999 1 640px"),
      card("Actions per day", barChart({ labels, every, stacked: true, width: 680, height: 220, aria: "Actions per day",
        series: [["hold node", C.cyan], ["request cooling", C.blue], ["flag", C.orange]].map(([k, color]) => ({ name: k, color, values: data.days.map((d) => d.actions[k] || 0) })) }),
      legend([["hold", C.cyan], ["cooling request", C.blue], ["flag", C.orange]]), "999 1 640px"));
  }

  function distributions() {
    const lead = data.total.cassandra.lead_hist;
    const waits = data.total.wait_hist.slice(1, 31).concat([data.total.wait_hist.slice(31).reduce((a, b) => a + b, 0)]);
    const hours = data.total.hour_hot_min;
    return el("div", { style: "display:flex;flex-wrap:wrap;gap:16px;margin-bottom:16px" },
      card("Warning lead time (min)", el("div", {}, barChart({ labels: lead.map((_, i) => (i === 14 ? "15+" : `${i + 1}`)), series: [{ values: lead, color: C.orange }], width: 480, height: 200, aria: "Warning lead time" }),
        el("p", { class: "note" }, "15+ = warning already active 15 min before crossing."))),
      card("Job delay (min)", el("div", {}, barChart({ labels: waits.map((_, i) => (i === 30 ? "30+" : `${i + 1}`)), series: [{ values: waits, color: C.slate }], every: 3, width: 480, height: 200, aria: "Job delay" }),
        el("p", { class: "note" }, "Upper bound: assumes the job is not rescheduled to another node."))),
      card("Node-minutes ≥75 °C by hour (UTC)", barChart({ labels: hours.map((_, h) => String(h).padStart(2, "0")), series: [{ values: hours.map((v) => v / 1000), color: C.red }], every: 3, width: 480, height: 200, fmtY: (v) => `${v.toFixed(0)}k`, aria: "Hot node-minutes by hour" })));
  }

  function benchmark() {
    const R = data.rates;
    const rows = [["Cassandra (P ≥ 0.35)", R.cassandra, true], ["Alert at 70 °C", R.alert70], ["Alert at 72 °C", R.alert72], ["Alert at 75 °C (current)", R.alert75]].map(([name, r, bold]) =>
      el("tr", {}, el("th", { scope: "row", style: `text-align:left;font-weight:${bold ? 700 : 400}` }, name),
        ["recall", "recall_early"].map((k) => el("td", { style: "text-align:right" }, share(r[k]))),
        el("td", { style: "text-align:right" }, r.median_lead_min ?? "–"), el("td", { style: "text-align:right" }, share(r.precision)),
        el("td", { style: "text-align:right" }, num(r.false_alarms_per_day))));
    return el("section", { class: "card", style: "flex:1 1 560px" }, el("h2", { class: "h2" }, "Benchmark vs threshold alerts · 15 min"),
      el("table", { class: "t" }, el("thead", {}, el("tr", {}, ["Method", "Recall", "Recall ≥5 min", "Median lead (min)", "Precision", "False alarms / day"].map((h, i) => el("th", { style: i ? "text-align:right" : null }, h)))), el("tbody", {}, rows)),
      el("p", { class: "note" }, `${num(data.total.events)} events scored. The 75 °C alert fires at the threshold: zero lead time.`));
  }

  function exposure() {
    const g = data.total.gpu_hot_min, rows = [];
    g.forEach((gpus, n) => gpus.forEach((v, k) => { if (v) rows.push([n, k, v]); }));
    rows.sort((a, b) => b[2] - a[2]);
    return el("section", { class: "card", style: "flex:1 1 420px" }, el("h2", { class: "h2" }, "Heat exposure · most time ≥75 °C"),
      el("table", { class: "t" }, el("thead", {}, el("tr", {}, ["Node", "GPU", "Hours ≥75 °C", "Share of period"].map((h, i) => el("th", { style: i > 1 ? "text-align:right" : null }, h)))),
        el("tbody", {}, rows.slice(0, 10).map(([n, k, v]) => el("tr", {}, el("td", {}, el("a", { href: `#live?node=${n}` }, n)), el("td", {}, `GPU${k}`),
          el("td", { style: "text-align:right" }, (v / 60).toFixed(1)), el("td", { style: "text-align:right" }, pct(v, data.total.minutes)))))),
      el("p", { class: "note" }, `${rows.length.toLocaleString("en-GB")} of 3,920 GPUs spent time at or above 75 °C. Long exposure shortens hardware life: candidates for maintenance checks.`));
  }

  function heatmap() {
    const days = data.days, cw = Math.max(4, Math.min(12, 700 / days.length)), ch = 6, L = 30;
    const mx = Math.max(1, ...days.flatMap((d) => d.rack_hot_min));
    const ramp = (x) => { const s = [[18, 58, 107], [63, 209, 166], [242, 212, 59], [255, 138, 42], [255, 46, 77]]; const f = x * (s.length - 1), i = Math.min(s.length - 2, Math.floor(f)), t = f - i; return `rgb(${s[i].map((c, j) => Math.round(c + (s[i + 1][j] - c) * t)).join(",")})`; };
    const s = svg("svg", { viewBox: `0 0 ${L + days.length * cw + 4} ${6 + 49 * ch + 22}`, width: "100%", role: "img", "aria-label": "Hot minutes by rack and day" });
    days.forEach((d, k) => {
      d.rack_hot_min.forEach((v, r) => s.append(svg("rect", { x: L + k * cw, y: 6 + r * ch, width: cw - 1, height: ch - 1, fill: v ? ramp(Math.sqrt(v / mx)) : "#12233a" }, svg("title", {}, `Rack ${r}, ${d.date}: ${v.toLocaleString("en-GB")} node-minutes ≥75 °C`))));
      if (k % Math.max(1, Math.ceil(days.length / 10)) === 0) s.append(svg("text", { x: L + k * cw + cw / 2, y: 6 + 49 * ch + 14, fill: "#a3b8cf", "font-size": 8, "text-anchor": "middle" }, d.date.slice(5).replace("-", "/")));
    });
    for (let r = 0; r < 49; r += 8) s.append(svg("text", { x: L - 4, y: 6 + r * ch + 6, fill: "#a3b8cf", "font-size": 8, "text-anchor": "end" }, `R${r}`));
    return el("section", { class: "card", style: "flex:999 1 560px" }, el("h2", { class: "h2" }, "Hot minutes by rack and day"), el("div", { style: "overflow-x:auto" }, s),
      el("p", { class: "note" }, `Node-minutes ≥75 °C per rack per day · √ scale, max ${mx.toLocaleString("en-GB")}.`));
  }

  function handover() {
    const h = data.handover, r = h.responses, a = h.actions;
    const lines = [
      `Shift handover · ${fmtTime(h.from)}–${fmtTime(data.time)} ${window.Cassandra.settings.tz}`,
      `75 °C events: ${h.events} (actioned ${r.acted}, flagged ${r.flagged}, warned without action ${r.warned}, missed ${r.missed})`,
      `Actions: ${a["hold node"] || 0} holds, ${a["request cooling"] || 0} cooling requests, ${a.flag || 0} flags; ${h.jobs_waited} jobs delayed`,
      `Open now: ${h.open_warnings} warnings, ${h.open_hot} hot nodes`,
      `Nagios: ${h.health.down.length} nodes down${h.health.down.length ? ` (${h.health.down.join(", ")})` : ""}, ${h.health.drained.length} drained`,
    ];
    const copy = el("button", { class: "btn ghost" }, "Copy summary");
    copy.addEventListener("click", async () => { try { await navigator.clipboard.writeText(lines.join("\n")); copy.textContent = "Copied"; } catch (_) { copy.textContent = "Copy failed"; } });
    return el("section", { class: "card", style: "flex:1 1 420px" },
      el("div", { style: "display:flex;justify-content:space-between;gap:8px;align-items:start" }, el("h2", { class: "h2" }, "Shift handover · last 8 h"), copy),
      el("ul", { style: "margin:0;padding-left:18px;font-size:13px;line-height:1.7" }, lines.slice(1).map((l) => el("li", {}, l))));
  }

  async function refresh() {
    try {
      data = await api(`/api/history?period=${period}`);
      render();
    } catch (e) { console.error(e); sec.replaceChildren(el("div", { class: "placeholder" }, "Could not load the history.")); }
  }

  function render() {
    if (!data) return;
    if (!data.total) { sec.replaceChildren(el("div", { class: "placeholder" }, "No history yet: predictions start on 11 January 2022.")); return; }
    sec.replaceChildren(header(), cards(), perDay(), distributions(),
      el("div", { style: "display:flex;flex-wrap:wrap;gap:16px;margin-bottom:16px" }, benchmark(), handover()),
      el("div", { style: "display:flex;flex-wrap:wrap;gap:16px;margin-bottom:16px" }, heatmap(), exposure()));
  }

  window.Cassandra.tab("history", { refresh, render });
})();
