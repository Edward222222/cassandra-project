// Live tab (#56): one node, its forecasts and warning, the rules' action, its jobs and sensors.
"use strict";
(() => {
  const { el, api, fmtTemp, fmtTime, settings } = window.Cassandra;
  const { lineChart, spark } = window.Charts;
  const C = { cyan: "#2ee6d6", orange: "#ffa733", red: "#ff5d6c", blue: "#6aa8ff", slate: "#7f93ad", mute: "#8fa6c2", dim: "#5d7898" };
  const ROW = (rack) => (rack < 18 ? "A" : rack < 33 ? "B" : "C");
  const SENSORS = [
    ["total_power", "Node power", "W", C.blue, 0], ["p0_power", "CPU0 power", "W", C.blue, 0],
    ["fan0_0", "Fan0", "rpm", C.slate, 0], ["ambient", "Inlet air", "temp", C.slate, 1],
    ["gpu0_mem_temp", "GPU0 memory", "temp", C.orange, 1], ["gpu1_core_temp", "GPU1", "temp", C.cyan, 1],
    ["gpu3_core_temp", "GPU2", "temp", C.cyan, 1], ["gpu4_core_temp", "GPU3", "temp", C.cyan, 1],
    ["p0_core0_temp", "CPU0 core", "temp", C.slate, 1], ["p0_vdd_temp", "CPU0 VDD", "temp", C.slate, 1],
  ];
  const sec = document.getElementById("tab-live");
  let node = null, follow = true, data = null, warnAt = 0.35;

  const toUnit = (c) => (c === null || c === undefined ? null : settings.units === "F" ? c * 9 / 5 + 32 : c);
  const unit = () => (settings.units === "F" ? "°F" : "°C");

  function stat(label, value, sub, color) {
    return el("div", { class: "card" }, el("p", { class: "lab" }, label),
      el("p", { class: "big", style: color ? `color:${color}` : null }, value), sub ? el("p", { class: "note", style: "margin-top:4px" }, sub) : null);
  }

  async function refresh() {
    try {
      const st = window.Cassandra.state.status;
      if (st && st.limits) warnAt = st.limits.warn_threshold;
      if (follow || node === null) {
        const d = (await api("/api/decisions?limit=1")).decisions[0];
        if (d && d.node !== null && d.node !== undefined) node = d.node;
        else if (node === null) node = 0;
      }
      data = await api(`/api/node/${node}`);
      render();
    } catch (e) { console.error(e); sec.replaceChildren(el("div", { class: "placeholder" }, "Could not load this node.")); }
  }

  function header() {
    const input = el("input", { type: "number", min: 0, max: 979, value: node, "aria-label": "Node", style: "width:90px;background:#10223a;border:1px solid #24456a;border-radius:8px;padding:8px" });
    const go = () => { const n = +input.value; if (n >= 0 && n < 980) { follow = false; location.hash = `#live?node=${n}`; } };
    input.addEventListener("change", go);
    const cb = el("input", { type: "checkbox", checked: follow ? true : null });
    cb.addEventListener("change", () => { follow = cb.checked; if (follow) { history.replaceState(null, "", "#live"); refresh(); } });
    const state = data.node_state === "ok" ? null : el("span", { class: `chiptag ${data.node_state}`, style: "background:#4a3110;color:#ffa733;margin-left:8px" },
      data.node_state === "silent" ? "Node not reporting" : "Some sensors missing");
    return el("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;margin-bottom:14px" },
      el("div", {}, el("h1", { style: "margin:0;font-size:24px" }, `Node ${data.node}`, state),
        el("div", { class: "small", style: "font-size:13px" }, `Rack ${data.rack} · Row ${ROW(data.rack)} · Slot ${data.node % 20 + 1}/20 · 4× V100`)),
      el("div", { style: "display:flex;gap:10px;align-items:center;flex-wrap:wrap" },
        el("label", { class: "small", style: "display:flex;gap:8px;align-items:center;font-size:13px" }, "Node", input),
        el("label", { class: "chip", style: "gap:8px" }, cb, "Follow actions")));
  }

  function cards() {
    const r = data.readings, last = (k) => r[k][r[k].length - 1];
    const w15 = data.warn[15][data.warn[15].length - 1];
    const f = data.forecast;
    const fc = [5, 10, 15].map((h) => (f[h] === null ? "–" : toUnit(f[h]).toFixed(1))).join(" · ");
    const warning = w15 !== null && w15 >= warnAt;
    return el("div", { class: "grid", style: "grid-template-columns:repeat(6,minmax(0,1fr));margin-bottom:16px" },
      stat("GPU0 temp", fmtTemp(last("gpu0_core_temp")), "IPMI"),
      stat("Node power", last("total_power") === null ? "–" : `${Math.round(last("total_power")).toLocaleString("en-GB")} W`, "IPMI"),
      stat("Forecast 5 / 10 / 15 min", el("span", { style: "font-size:22px" }, fc), `${unit()} · GBM`, C.orange),
      stat("P(≥75 °C) · 15 min", w15 === null ? "–" : w15.toFixed(2), warning ? `WARNING · threshold ${warnAt}` : `threshold ${warnAt}`, warning ? C.red : null),
      stat("Job-start risk", data.last_start ? data.last_start.risk.toFixed(2) : "–", data.last_start ? `last job start ${fmtTime(data.last_start.time)}` : "no job start in this period"),
      stat("Fan · inlet air", el("span", { style: "font-size:19px" }, `${last("fan0_0") === null ? "–" : Math.round(last("fan0_0")).toLocaleString("en-GB")} rpm · ${fmtTemp(last("ambient"))}`), "IPMI"));
  }

  function mainChart() {
    const t = data.readings.gpu0_core_temp, n = t.length;
    const vals = t.concat(data.forecast_as_issued[15], data.forecast[15] === null ? [] : [data.forecast[15]]).filter((v) => v !== null);
    let lo = Math.floor(Math.min(60, ...vals) / 5) * 5, hi = Math.max(80, Math.ceil(Math.max(...vals) / 5) * 5);
    const now = t[n - 1];
    const pts = now === null || data.forecast[5] === null ? [] : [{ i: n - 1, y: toUnit(now), color: C.orange }]
      .concat([5, 10, 15].map((h) => ({ i: n - 1 + h, y: toUnit(data.forecast[h]), color: C.orange, label: toUnit(data.forecast[h]).toFixed(1) })));
    const labels = [];
    for (let i = 0; i < n; i += 30) labels.push({ i, text: fmtTime(data.times[i]) });
    labels.push({ i: n - 1 + 15, text: "+15 min", anchor: "end" });
    const ticks = []; for (let v = lo; v <= hi; v += 5) ticks.push(toUnit(v));
    return lineChart({ n, ahead: 15, height: 300, yMin: toUnit(lo), yMax: toUnit(hi), yTicks: ticks, fmtY: (v) => v.toFixed(0),
      series: [{ values: data.forecast_as_issued[15].map(toUnit), color: C.orange, width: 1.2, dash: "3 3", opacity: 0.75 },
        { values: t.map(toUnit), color: C.cyan, width: 1.8 }],
      hlines: [{ y: toUnit(75), color: C.red, label: `75 °C threshold` }], points: pts, labels, now: n - 1,
      aria: "GPU0 temperature with forecasts" });
  }

  function warnChart() {
    const n = data.warn[15].length;
    return lineChart({ n, ahead: 15, height: 110, yMin: 0, yMax: 1, yTicks: [0, 0.5, 1], fmtY: (v) => v,
      series: [{ values: data.warn[5], color: C.dim, width: 1 }, { values: data.warn[10], color: C.mute, width: 1 }, { values: data.warn[15], color: C.red, width: 1.8 }],
      hlines: [{ y: warnAt, color: C.red, label: `threshold ${warnAt}` }], now: n - 1, aria: "Warning probability" });
  }

  function legend(items) {
    return el("div", { style: "display:flex;flex-wrap:wrap;gap:14px;font-size:12px;color:#a3b8cf" },
      items.map(([t, c, dash]) => el("span", { style: "display:flex;align-items:center;gap:6px" },
        el("span", { style: dash ? `width:14px;border-top:2px dashed ${c}` : `width:14px;height:3px;background:${c}` }), t)));
  }

  function accuracy() {
    const t = data.readings.gpu0_core_temp;
    const mae = (pred, lag) => { let s = 0, k = 0; t.forEach((a, i) => { const p = lag ? t[i - lag] : pred[i]; if (a !== null && p !== null && p !== undefined) { s += Math.abs(p - a); k++; } }); return k ? s / k : null; };
    const rows = [5, 10, 15].map((h) => el("tr", {}, el("td", {}, `${h} min`),
      el("td", { style: "text-align:right;color:#ffa733;font-weight:600" }, fmt(mae(data.forecast_as_issued[h]))), el("td", { style: "text-align:right" }, fmt(mae(null, h)))));
    function fmt(v) { return v === null ? "–" : `${(settings.units === "F" ? v * 9 / 5 : v).toFixed(2)} ${unit()}`; }
    let events = 0, hotMin = 0;
    t.forEach((a, i) => { if (a !== null && a >= 75) { hotMin++; if (t.slice(Math.max(0, i - 10), i).every((b) => b === null || b < 75) && i >= 10) events++; } });
    return el("div", { style: "display:flex;flex-wrap:wrap;gap:16px;margin-top:12px" },
      el("div", { style: "flex:1 1 300px" }, el("h2", { class: "h2" }, `Forecast accuracy · this node, ${Math.round(t.length / 60)} h`),
        el("table", { class: "t" }, el("thead", {}, el("tr", {}, el("th", {}, "Horizon"), el("th", { style: "text-align:right" }, "GBM MAE"), el("th", { style: "text-align:right" }, "Persistence MAE"))), el("tbody", {}, rows))),
      el("div", { class: "grid", style: "flex:1 1 260px;grid-template-columns:repeat(2,minmax(0,1fr));align-content:start" },
        stat("75 °C events · 3 h", events, "after ≥10 min below", C.red), stat("Minutes ≥75 °C · 3 h", hotMin, `of ${t.length}`)));
  }

  function actionCard() {
    const d = data.decisions[0];
    const box = el("section", { class: "card", style: d ? "border:1.5px solid #ffa733" : null });
    if (!d) return box.append(el("p", { class: "lab" }, "Action"), el("h2", { style: "margin:0 0 6px;font-size:18px" }, "No action on this node yet"),
      el("p", { class: "small", style: "font-size:13px" }, "The rules act when a warning lasts long enough or a risky job starts.")), box;
    const title = d.action === "hold node" ? `Hold · ${d.limits.hold_min} min` : d.action === "flag" ? "Flagged" : "Cooling requested";
    // "rack is the problem" failing is good news: the node, not the rack, is the problem
    const named = (k, ok) => (k === "rack is the problem" ? ["Not a rack-wide problem", !ok] : [k[0].toUpperCase() + k.slice(1), ok]);
    const checks = Object.entries(d.checks).map(([key, { passed, detail: why }]) => { const [k, ok] = named(key, passed); return el("li", { style: "display:flex;gap:8px;padding:5px 0;border-bottom:1px solid #1b3553" },
      el("span", { "aria-hidden": "true", style: `color:${ok ? C.cyan : "#ff9aa4"};font-weight:700;width:14px` }, ok ? "✓" : "×"),
      el("span", {}, el("b", { style: "font-weight:600" }, k), el("br"), el("span", { class: "small", style: "font-size:12px" }, why))); });
    box.append(el("p", { class: "lab", style: "color:#ffa733;font-weight:600" }, `Action · ${fmtTime(d.time)}`),
      el("h2", { style: "margin:0 0 6px;font-size:20px" }, title),
      data.held_until ? el("p", { style: "margin:0 0 4px" }, `No new jobs scheduled on node ${data.node} until ${fmtTime(data.held_until)}.`)
        : el("p", { class: "small", style: "font-size:13px;margin:0 0 4px" }, d.action === "hold node" ? (d.override ? `Released early by ${d.override.actor} at ${fmtTime(d.override.time)}.` : "Hold has ended.") : ""),
      el("p", { class: "small", style: "font-size:13px;margin:0" }, `Trigger: ${d.reason}.`),
      el("ul", { style: "list-style:none;padding:0;margin:12px 0;font-size:13px" }, checks),
      el("div", { style: "display:flex;gap:8px" },
        el("a", { href: `#audit?node=${data.node}`, class: "btn", style: "flex:1;text-align:center;text-decoration:none" }, "View log"),
        data.held_until ? window.Cassandra.reasonButton("Release hold", "why release? e.g. known benchmark", async (why) => {
          await window.Cassandra.send(`/api/overrides/hold/${data.node}/release?reason=${encodeURIComponent(why)}`);
          await refresh();
        }, { style: "flex:1" }) : el("button", { class: "btn ghost", style: "flex:1", disabled: true, title: "Only a hold in force can be released" }, "Release hold")));
    return box;
  }

  function causeCard() {
    const h = data.hint, color = h.kind === "cooling" ? C.blue : h.kind === "workload" ? C.orange : "#a3b8cf";
    const gpus = data.gpus.map((g) => el("tr", {}, el("td", {}, `GPU${g.gpu}`),
      el("td", { style: "text-align:right" }, g.clock_mhz === null ? "–" : `${Math.round(g.clock_mhz)} MHz`),
      el("td", { style: "text-align:right" }, g.power_w === null ? "–" : `${Math.round(g.power_w)} W`),
      el("td", { style: `text-align:right;color:${g.state === "reduced" ? C.orange : g.state === "full speed" ? C.cyan : "#a3b8cf"}` }, g.state,
        g.age_min ? el("div", { class: "small" }, g.age_min >= 120 ? `last ${Math.round(g.age_min / 60)} h ago` : `${g.age_min} min ago`) : null)));
    return el("section", { class: "card" },
      el("h2", { class: "h2" }, "Workload or cooling?"),
      el("p", { style: `margin:0 0 12px;color:${color};font-size:13px` }, h.text),
      el("h2", { class: "h2" }, "GPU clocks"),
      el("table", { class: "t" }, el("thead", {}, el("tr", {}, el("th", {}, "GPU"), el("th", { style: "text-align:right" }, "Clock"), el("th", { style: "text-align:right" }, "Power"), el("th", { style: "text-align:right" }, "State"))), el("tbody", {}, gpus)),
      el("p", { class: "note" }, "Maximum 1,530 MHz. Reduced: busy and below 98% of maximum. Clocks come from Ganglia, which reports in bursts."));
  }

  function jobsCard() {
    const rows = data.jobs.length ? data.jobs.map((j) => el("tr", {},
      el("td", {}, j.job, j.running ? el("span", { class: "chiptag", style: "background:#0f3d3a;color:#2ee6d6;margin-left:6px" }, "running") : null),
      el("td", { style: "white-space:nowrap" }, fmtTime(j.start, { day: "numeric", month: "short" })), el("td", { style: "text-align:right" }, j.nodes),
      el("td", { style: "text-align:right" }, j.gpus ?? "–"), el("td", { style: "text-align:right" }, j.limit_min ? `${Math.round(j.limit_min / 60)} h` : "–"),
      el("td", { style: "text-align:right" }, j.qos ?? "–"), el("td", { style: "text-align:right" }, j.start_risk === null ? "–" : j.start_risk.toFixed(2))))
      : [el("tr", {}, el("td", { colspan: 7, class: "small" }, "No jobs on this node in the last 24 h."))];
    return el("section", { class: "card" }, el("h2", { class: "h2" }, `Jobs · node ${data.node}, last 24 h`),
      el("table", { class: "t" }, el("thead", {}, el("tr", {}, ["Job", "Started", "Nodes", "GPUs", "Limit", "QoS", "Start risk"].map((h, i) => el("th", { style: i > 1 ? "text-align:right" : null }, h)))), el("tbody", {}, rows)),
      el("p", { class: "note" }, "Job and user IDs pseudonymised."));
  }

  function sensors() {
    return el("section", {}, el("h2", { class: "h2" }, "Node telemetry · 3 h"),
      el("div", { class: "grid", style: "grid-template-columns:repeat(5,minmax(0,1fr))" }, SENSORS.map(([k, label, u, color, nd]) => {
        const v = data.readings[k], s = data.sensors[k], last = v[v.length - 1];
        const isT = u === "temp";
        const show = (x) => (isT ? fmtTemp(x, nd) : `${Math.round(x).toLocaleString("en-GB")} ${u}`);
        let value, sub;
        if (s.state === "ok") { value = show(last); const good = v.filter((x) => x !== null); sub = `range ${show(Math.min(...good))} – ${show(Math.max(...good))}`; }
        else if (s.state === "unavailable") { value = "–"; sub = "Not regularly reported by this sensor"; }
        else { value = "missing"; sub = s.minutes_since === null ? "No reading in the last day" : `Last reading ${s.minutes_since} min ago`; }
        return el("div", { class: "card", style: "padding:12px 14px" }, el("p", { class: "lab" }, label),
          el("p", { style: `margin:0;font-size:20px;font-weight:700;${s.state === "missing" ? "color:#ffa733" : s.state === "unavailable" ? "color:#a3b8cf" : ""}` }, value),
          spark(isT ? v.map(toUnit) : v, color), el("p", { class: "note", style: "margin:0" }, sub));
      })),
      el("p", { class: "note" }, "GPU1–3 = IPMI gpu1, gpu3, gpu4. Gaps are missing readings, not interpolated."));
  }

  function render() {
    if (!data) return;
    sec.replaceChildren(header(), cards(),
      el("div", { style: "display:flex;flex-wrap:wrap;gap:16px;margin-bottom:16px" },
        el("section", { class: "card", style: "flex:999 1 640px" },
          el("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px" },
            el("h2", { class: "h2" }, "GPU0 temperature · −3 h / +15 min"),
            legend([["measured", C.cyan], ["forecast", C.orange], ["15-min forecast, as issued", C.orange, true], ["75 °C threshold", C.red, true]])),
          mainChart(),
          el("h2", { class: "h2", style: "margin-top:6px" }, "P(≥75 °C) by horizon"),
          legend([["15 min", C.red], ["10 min", C.mute], ["5 min", C.dim]]), warnChart(),
          el("p", { class: "note" }, "Forecast = expected temperature; warning = probability of touching 75 °C."),
          accuracy()),
        el("aside", { style: "flex:1 1 320px;display:flex;flex-direction:column;gap:16px" }, actionCard(), causeCard(), jobsCard())),
      sensors());
  }

  window.Cassandra.tab("live", {
    open(params) { if (params.has("node")) { node = +params.get("node"); follow = false; } },
    refresh, render,
  });
})();
