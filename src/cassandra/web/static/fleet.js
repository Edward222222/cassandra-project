// Fleet tab (#57): all 980 nodes on the real floor plan, machine-wide figures and actions.
"use strict";
(() => {
  const { el, api, fmtTemp, fmtTime, settings } = window.Cassandra;
  const { svg, lineChart } = window.Charts;
  // rack -> [X, Y] grid position, from the dataset authors' room layout (racks_spatial_distribution.md)
  const RACKS = [[21,2],[20,2],[19,2],[18,2],[17,2],[16,2],[15,2],[14,2],[13,2],[12,2],[11,2],[10,2],[9,2],[8,2],[7,2],[6,2],[5,2],[4,2],
    [20,6],[19,6],[18,6],[17,6],[16,6],[15,6],[14,6],[12,6],[11,6],[10,6],[9,6],[7,6],[6,6],[5,6],[4,6],
    [20,10],[19,10],[18,10],[17,10],[16,10],[15,10],[14,10],[13,10],[12,10],[11,10],[10,10],[9,10],[7,10],[6,10],[5,10],[4,10]];
  const ROWS = { 2: "A", 6: "B", 10: "C" };
  const STOPS = [[0, [18, 58, 107]], [0.3, [31, 143, 191]], [0.5, [63, 209, 166]], [0.68, [242, 212, 59]], [0.82, [255, 138, 42]], [1, [255, 46, 77]]];
  const STOPS_CB = [[0, [40, 30, 110]], [0.35, [60, 110, 200]], [0.6, [120, 180, 220]], [0.8, [240, 170, 60]], [1, [215, 95, 0]]];
  const C = { cyan: "#2ee6d6", orange: "#ffa733", red: "#ff5d6c", blue: "#6aa8ff", none: "#2a3646" };
  const MODES = {
    temp: { label: "GPU0 temp", key: "gpu0_core_temp", lo: 25, hi: 80, fmt: (v) => fmtTemp(v) },
    warn: { label: "P(≥75 °C)", key: "warn15", lo: 0, hi: 1, fmt: (v) => v.toFixed(2) },
    power: { label: "Power", key: "total_power", lo: 300, hi: 1500, fmt: (v) => `${Math.round(v)} W` },
    fan: { label: "Fan", key: "fan0_0", lo: 2000, hi: 10000, fmt: (v) => `${Math.round(v)} rpm` },
    inlet: { label: "Inlet air", key: "ambient", lo: 15, hi: 32, fmt: (v) => fmtTemp(v) },
    alloc: { label: "Allocation" }, state: { label: "Node state" },
  };
  const STATE_COLORS = { ok: "#1f4f4a", partial: "#ffa733", silent: "#7f93ad", drained: "#6aa8ff", down: "#ff5d6c", idle: "#1d3550", busy: "#2ee6d6" };
  const sec = document.getElementById("tab-fleet");
  let data = null, mode = "temp", focusRack = null;

  function ramp(x) {
    const st = settings.cb ? STOPS_CB : STOPS;
    x = Math.min(1, Math.max(0, x));
    let i = 1; while (i < st.length - 1 && x > st[i][0]) i++;
    const [a, ca] = st[i - 1], [b, cb] = st[i], f = (x - a) / (b - a || 1);
    return `rgb(${ca.map((c, j) => Math.round(c + (cb[j] - c) * f)).join(",")})`;
  }
  function stateOf(n) {
    if (data.health.down.includes(n)) return "down";
    if (data.health.drained.includes(n)) return "drained";
    return data.node_state[n];
  }
  function colourOf(n) {
    if (mode === "state") return STATE_COLORS[stateOf(n)];
    if (mode === "alloc") return data.allocated ? STATE_COLORS[data.allocated[n] ? "busy" : "idle"] : C.none;
    const m = MODES[mode], v = (data[m.key] || [])[n];
    return v === null || v === undefined ? C.none : ramp((v - m.lo) / (m.hi - m.lo));
  }

  function stat(label, value, sub, color) {
    return el("div", { class: "card" }, el("p", { class: "lab" }, label), el("p", { class: "big", style: color ? `color:${color}` : null }, value), sub ? el("p", { class: "note", style: "margin-top:4px" }, sub) : null);
  }

  function cards() {
    const t = data.gpu0_core_temp, warnAt = data.warn_threshold;
    const hot = t.filter((v) => v !== null && v >= 75).length;
    const warnings = (data.warn15 || []).filter((p) => p !== null && p >= warnAt).length;
    const temps = t.filter((v) => v !== null);
    const nodata = data.node_state_counts;
    const power = data.series.power_kw[data.series.power_kw.length - 1];
    const alloc = data.allocated ? data.allocated.reduce((a, b) => a + b, 0) : null;
    const lim = window.Cassandra.state.status?.limits || {};
    return el("div", { class: "grid", style: "grid-template-columns:repeat(9,minmax(0,1fr));margin-bottom:16px" },
      stat("Nodes ≥75 °C", hot, "threshold alert active", C.red),
      stat("Active warnings", data.warn15 ? warnings : "–", `P ≥ ${warnAt} · 15 min`, C.orange),
      stat("Nodes on hold", el("span", {}, data.held.length, el("span", { class: "small", style: "font-size:14px" }, ` / ${Math.floor((lim.max_held_share || 0.05) * 980)}`)), "no new jobs scheduled", C.cyan),
      stat("Holds · 60 min", el("span", {}, data.holds_last_hour, el("span", { class: "small", style: "font-size:14px" }, ` / ${lim.max_holds_per_hour ?? 30}`)), "rate limit"),
      stat("Cooling requests", data.cooling_racks.length ? data.cooling_racks.map((r) => `rack ${r}`).join(", ") : "none", "last 30 min", C.blue),
      stat("Total power", power === undefined ? "–" : `${Math.round(power).toLocaleString("en-GB")} kW`, "IPMI, all nodes"),
      stat("Allocated nodes", alloc ?? "–", "Slurm job table"),
      stat("Not reporting", nodata.silent, `${nodata.partial} partial · ${data.health.drained.length} drained · ${data.health.down.length} down`, nodata.silent ? C.orange : null),
      stat("Mean GPU0", temps.length ? fmtTemp(temps.reduce((a, b) => a + b, 0) / temps.length) : "–", "fleet"));
  }

  function plan() {
    const CW = 24, CH = 8, SX = 32, RH = 230;
    const x = (X) => 30 + (21 - X) * SX, y = (Y) => 24 + { 2: 0, 6: 1, 10: 2 }[Y] * RH;
    const held = new Set(data.held.map((h) => h.node));
    const warnAt = data.warn_threshold;
    const s = svg("svg", { viewBox: `0 0 ${x(4) + CW + 16} ${y(10) + 20 * CH + 24}`, width: "100%", role: "img", "aria-label": `Floor plan coloured by ${MODES[mode].label}` });
    RACKS.forEach(([X, Y], r) => {
      const x0 = x(X), yb = y(Y) + 20 * CH;
      if (data.cooling_racks.includes(r)) s.append(svg("rect", { x: x0 - 4, y: yb - 20 * CH - 4, width: CW + 8, height: 20 * CH + 8, fill: "none", stroke: C.blue, "stroke-width": 2.5, rx: 3 }));
      if (focusRack === r) s.append(svg("rect", { x: x0 - 6, y: yb - 20 * CH - 6, width: CW + 12, height: 20 * CH + 12, fill: "none", stroke: "#fff", "stroke-width": 1.5, "stroke-dasharray": "4 3", rx: 4 }));
      for (let k = 0; k < 20; k++) {
        const n = r * 20 + k, yy = yb - (k + 1) * CH;
        const cell = svg("rect", { x: x0, y: yy, width: CW, height: CH - 1, fill: colourOf(n), style: "cursor:pointer" },
          svg("title", {}, tip(n)));
        cell.addEventListener("click", () => { location.hash = `#live?node=${n}`; });
        s.append(cell);
        if (held.has(n)) s.append(svg("rect", { x: x0 - 1, y: yy - 1, width: CW + 2, height: CH + 1, fill: "none", stroke: "#fff", "stroke-width": 2, "pointer-events": "none" }));
        else if (data.warn15 && data.warn15[n] >= warnAt) s.append(svg("rect", { x: x0, y: yy, width: CW, height: CH - 1, fill: "none", stroke: C.orange, "stroke-width": 1.5, "pointer-events": "none" }));
      }
      s.append(svg("text", { x: x0 + CW / 2, y: yb + 13, fill: "#a3b8cf", "font-size": 9, "text-anchor": "middle" }, r));
    });
    for (const Y of [2, 6, 10]) s.append(svg("text", { x: 4, y: y(Y) + 80, fill: C.cyan, "font-size": 13, "font-weight": 600 }, ROWS[Y]));
    return s;
  }

  function tip(n) {
    const t = data.gpu0_core_temp[n], p = data.warn15 ? data.warn15[n] : null;
    const checks = data.health.checks[n];
    return `Node ${n} · rack ${Math.floor(n / 20)}\nGPU0 ${fmtTemp(t)} · P(15 min) ${p === null ? "–" : p.toFixed(2)}\nPower ${data.total_power[n] === null ? "–" : Math.round(data.total_power[n]) + " W"} · inlet ${fmtTemp(data.ambient[n])}\nState: ${stateOf(n)}${checks ? "\nFailing: " + checks.join(", ") : ""}`;
  }

  function legendFor() {
    if (mode === "state") return Object.entries({ ok: "reporting", partial: "some sensors missing", silent: "not reporting", drained: "drained (Nagios)", down: "down (Nagios ping)" })
      .map(([k, t]) => el("span", { style: "display:flex;align-items:center;gap:6px" }, el("span", { style: `width:12px;height:8px;background:${STATE_COLORS[k]}` }), t));
    if (mode === "alloc") return [["busy", "running a job"], ["idle", "idle"]].map(([k, t]) => el("span", { style: "display:flex;align-items:center;gap:6px" }, el("span", { style: `width:12px;height:8px;background:${STATE_COLORS[k]}` }), t));
    const m = MODES[mode], grad = `linear-gradient(90deg,${[0, 0.2, 0.4, 0.6, 0.8, 1].map(ramp).join(",")})`;
    const items = [el("span", { style: "display:flex;align-items:center;gap:8px" }, m.fmt(m.lo), el("span", { style: `width:160px;height:10px;border-radius:3px;background:${grad}` }), m.fmt(m.hi))];
    if (mode === "inlet") {
      const out = data.ambient.filter((v) => v !== null && (v < 18 || v > 27)).length;
      items.push(el("span", {}, `${out} nodes outside the ASHRAE recommended inlet range (18–27 °C)`));
    }
    return items;
  }

  function planCard() {
    const buttons = Object.entries(MODES).map(([k, m]) => {
      const b = el("button", { "aria-pressed": k === mode ? "true" : "false" }, m.label);
      b.addEventListener("click", () => { mode = k; render(); });
      return b;
    });
    return el("section", { class: "card", style: "flex:999 1 720px" },
      el("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;margin-bottom:8px" },
        el("h2", { class: "h2", style: "margin:0" }, "Floor plan · 49 racks × 20 nodes"), el("div", { role: "group", class: "seg", "aria-label": "Colour nodes by" }, buttons)),
      plan(),
      el("div", { style: "display:flex;flex-wrap:wrap;gap:16px;align-items:center;font-size:12px;color:#a3b8cf" }, legendFor(),
        el("span", { style: "display:flex;align-items:center;gap:6px" }, el("span", { style: "width:14px;height:8px;border:2px solid #fff" }), "on hold"),
        el("span", { style: "display:flex;align-items:center;gap:6px" }, el("span", { style: `width:14px;height:8px;border:1.5px solid ${C.orange}` }), "warning"),
        el("span", { style: "display:flex;align-items:center;gap:6px" }, el("span", { style: `width:14px;height:8px;border:2px solid ${C.blue}` }), "cooling requested")),
      el("p", { class: "note" }, `Layout per M100 ExaData rack map · node IDs ascend bottom to top · click a node to open it${data.health.time ? ` · Nagios as of ${fmtTime(data.health.time)}` : ""}`));
  }

  function feedCard() {
    const items = data.recent_actions.map((e) => {
      const color = { "hold node": ["#0f3d3a", C.cyan], "request cooling": ["#142c55", C.blue], flag: ["#4a3110", C.orange] }[e.action];
      const who = e.node === null || e.node === undefined ? `rack ${e.rack}` : el("a", { href: `#live?node=${e.node}` }, `node ${e.node}`);
      return el("li", { style: "padding:9px 0;border-bottom:1px solid #1b3553;display:flex;flex-direction:column;gap:4px" },
        el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap" }, el("span", { class: "small", style: "font-size:12px" }, fmtTime(e.time)),
          el("span", { class: "chiptag", style: `background:${color[0]};color:${color[1]}` }, e.action), el("b", { style: "font-size:13px" }, who), el("span", { class: "small", style: "font-size:12px" }, `rack ${e.rack}`)),
        el("div", { class: "small", style: "font-size:12px" }, e.reason));
    });
    return el("aside", { class: "card", style: "flex:1 1 320px" }, el("h2", { class: "h2" }, "Action feed"),
      el("ul", { style: "list-style:none;margin:0;padding:0" }, items.length ? items : el("li", { class: "small" }, "No actions yet.")),
      el("a", { href: "#audit", style: "display:inline-block;margin-top:10px;font-size:13px" }, "Audit log →"));
  }

  function table(title, nodes, cols) {
    return el("section", { class: "card" }, el("h2", { class: "h2" }, title),
      el("table", { class: "t" }, el("thead", {}, el("tr", {}, cols.map(([h, , right]) => el("th", { style: right ? "text-align:right" : null }, h)))),
        el("tbody", {}, nodes.map((n) => el("tr", {}, cols.map(([, f, right]) => el("td", { style: right ? "text-align:right" : null }, f(n))))))));
  }

  function rackStrip() {
    const warnAt = data.warn_threshold;
    const s = svg("svg", { viewBox: "0 0 980 120", width: "100%", role: "img", "aria-label": "Hottest node and warnings per rack" });
    for (let r = 0; r < 49; r++) {
      const ts = data.gpu0_core_temp.slice(r * 20, r * 20 + 20).filter((v) => v !== null);
      const mx = ts.length ? Math.max(...ts) : null;
      const w = data.warn15 ? data.warn15.slice(r * 20, r * 20 + 20).filter((p) => p !== null && p >= warnAt).length : 0;
      const x = 30 + r * 19.4, h = mx === null ? 0 : Math.max(0, (mx - 30) / 50 * 80);
      const bar = svg("rect", { x, y: 90 - h, width: 14, height: h, fill: mx === null ? C.none : ramp((mx - 25) / 55), style: "cursor:pointer" }, svg("title", {}, `Rack ${r}: hottest ${fmtTemp(mx)}, ${w} warning`));
      bar.addEventListener("click", () => { focusRack = r; render(); });
      s.append(bar);
      if (w) s.append(svg("text", { x: x + 7, y: 84 - h, fill: C.orange, "font-size": 10, "text-anchor": "middle" }, w));
      if (r % 4 === 0) s.append(svg("text", { x: x + 7, y: 106, fill: "#a3b8cf", "font-size": 9, "text-anchor": "middle" }, r));
    }
    const y75 = 90 - 45 / 50 * 80;
    s.append(svg("line", { x1: 30, x2: 980, y1: y75, y2: y75, stroke: C.red, "stroke-dasharray": "4 4" }), svg("text", { x: 26, y: y75 + 3, fill: C.red, "font-size": 9, "text-anchor": "end" }, "75"));
    return el("section", { class: "card", style: "margin-top:16px" }, el("h2", { class: "h2" }, "Rack max GPU0 temp · warning count"), s,
      el("p", { class: "note" }, "Click a rack to mark it on the floor plan."));
  }

  function seriesCard(title, series, colors, legend, fmtY = (v) => Math.round(v).toLocaleString("en-GB"), note) {
    const n = series[0].length, all = series.flat().filter((v) => v !== null);
    let lo = Math.min(...all), hi = Math.max(...all); const pad = (hi - lo) * 0.1 || 1; lo -= pad; hi += pad;
    const labels = data.series.times.map((t, k) => ({ i: k * 30, text: fmtTime(t) })).filter((l, k) => k % 2 === 0);
    return el("section", { class: "card" }, el("h2", { class: "h2" }, title),
      legend ? el("div", { style: "display:flex;gap:14px;font-size:12px;color:#a3b8cf;margin-bottom:4px" }, legend.map(([t, c]) => el("span", { style: "display:flex;align-items:center;gap:6px" }, el("span", { style: `width:14px;height:3px;background:${c}` }), t))) : null,
      lineChart({ n, width: 440, height: 160, yMin: lo, yMax: hi, yTicks: [lo + pad, (lo + hi) / 2, hi - pad], fmtY, series: series.map((v, k) => ({ values: v, color: colors[k] })), labels, aria: title }),
      note ? el("p", { class: "note" }, note) : null);
  }

  async function refresh() {
    try {
      data = await api("/api/fleet");
      data.warn_threshold = window.Cassandra.state.status?.limits?.warn_threshold ?? 0.35;
      render();
    } catch (e) { console.error(e); sec.replaceChildren(el("div", { class: "placeholder" }, "Could not load the fleet.")); }
  }

  function render() {
    if (!data) return;
    const t = data.gpu0_core_temp, p = data.warn15 || [];
    const order = [...t.keys()].filter((n) => t[n] !== null).sort((a, b) => t[b] - t[a]).slice(0, 8);
    const risk = [...t.keys()].filter((n) => t[n] !== null && t[n] < 75 && p[n] !== null && p[n] !== undefined).sort((a, b) => p[b] - p[a]).slice(0, 8);
    const rackRow = (n) => `${Math.floor(n / 20)} · ${ROWS[RACKS[Math.floor(n / 20)][1]]}`;
    const link = (n) => el("a", { href: `#live?node=${n}` }, n);
    const s = data.series;
    sec.replaceChildren(cards(),
      el("div", { style: "display:flex;flex-wrap:wrap;gap:16px" }, planCard(), feedCard()),
      el("div", { class: "grid", style: "grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-top:16px" },
        table("Hottest nodes", order, [["Node", link], ["Rack · row", rackRow], ["GPU0", (n) => el("b", { style: `color:${ramp((t[n] - 25) / 55)}` }, fmtTemp(t[n])), true], ["P(15 min)", (n) => (p[n] === undefined || p[n] === null ? "–" : p[n].toFixed(2)), true]]),
        table("Highest risk · currently <75 °C", risk, [["Node", link], ["Rack · row", rackRow], ["GPU0", (n) => fmtTemp(t[n]), true], ["P(15 min)", (n) => el("b", { style: p[n] >= data.warn_threshold ? `color:${C.red}` : null }, p[n].toFixed(2)), true]])),
      rackStrip(),
      el("div", { class: "grid", style: "grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin-top:16px" },
        seriesCard("Nodes ≥75 °C and warnings · 6 h", [s.hot, s.warnings], [C.red, C.orange], [["≥75 °C", C.red], ["warnings", C.orange]]),
        seriesCard("Total power (kW) · 6 h", [s.power_kw], [C.blue]),
        seriesCard("Allocated nodes · 6 h", [s.allocated || []], [C.cyan], null, undefined, "Source: Slurm job table.")));
  }

  window.Cassandra.tab("fleet", {
    open(params) { focusRack = params.has("rack") ? +params.get("rack") : null; },
    refresh, render,
  });
})();
