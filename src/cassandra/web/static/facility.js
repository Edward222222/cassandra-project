// Facility tab (#132): the machine room around the nodes. Power and PUE, the two liquid
// cooling loops, the six room air units, outdoor weather, loop alarms and Cassandra's
// cooling requests, beside the node-side picture.
"use strict";
(() => {
  const { el, api, fmtTime } = window.Cassandra;
  const { lineChart } = window.Charts;
  const C = { cyan: "#2ee6d6", orange: "#ffa733", red: "#ff5d6c", blue: "#6aa8ff", violet: "#b18cff", grey: "#7f93ab", green: "#5fd38d" };
  const sec = document.getElementById("tab-facility");
  let data = null;

  const num = (v, d = 1) => (v === null || v === undefined ? "–" : Number(v).toLocaleString("en-GB", { minimumFractionDigits: d, maximumFractionDigits: d }));
  const ago = (min) => (min === null ? "no data in 24 h" : min <= 1 ? "live" : min < 60 ? `${min} min ago` : `${Math.round(min / 60)} h ago`);
  const hhmm = (iso) => fmtTime(iso);

  function tile(label, value, unit, sub, color) {
    return el("div", { class: "card", style: "flex:1 1 170px;padding:14px 16px" },
      el("div", { class: "small", style: "font-size:12px" }, label),
      el("div", { style: `font-size:28px;font-weight:700;margin:4px 0 2px;color:${color || "#eef5ff"}` }, value, unit ? el("span", { style: "font-size:15px;font-weight:500;color:#a3b8cf;margin-left:4px" }, unit) : null),
      el("div", { class: "small", style: "font-size:12px" }, sub));
  }

  function chart(title, lines, { unit = "", digits = 1, note = null, height = 180, width = 640, legend = true } = {}) {
    const s = data.series, n = s.times.length;
    const all = lines.flatMap((l) => l.values.filter((v) => v !== null));
    if (!all.length) return el("section", { class: "card" }, el("h2", { class: "h2" }, title), el("p", { class: "small" }, "No readings in the last 6 hours."));
    let lo = Math.min(...all), hi = Math.max(...all);
    const pad = Math.max((hi - lo) * 0.12, hi === lo ? 1 : 0.05);
    lo -= pad; hi += pad;
    const fmtY = (v) => num(v, digits);
    const labels = [0, Math.floor(n / 2), n - 1].map((i, k) => ({ i, text: hhmm(s.times[i]), anchor: ["start", "middle", "end"][k] }));
    return el("section", { class: "card" },
      el("div", { style: "display:flex;justify-content:space-between;align-items:baseline;gap:8px;flex-wrap:wrap" }, el("h2", { class: "h2", style: "margin:0" }, title),
        legend ? el("div", { style: "display:flex;gap:12px;flex-wrap:wrap;font-size:12px;color:#a3b8cf" }, lines.map((l) => el("span", { style: "display:flex;align-items:center;gap:5px" },
          el("span", { style: `width:14px;height:0;border-top:2px ${l.dash ? "dashed" : "solid"} ${l.color}` }), l.name))) : null),
      lineChart({ n, width, height, yMin: lo, yMax: hi, yTicks: [lo + pad, (lo + hi) / 2, hi - pad], fmtY, labels, aria: title,
        series: lines.map((l) => ({ values: l.values, color: l.color, dash: l.dash ? "5 4" : null })) }),
      el("p", { class: "note" }, `Five-minute averages, last 6 hours${unit ? ` · ${unit}` : ""}.${note ? ` ${note}` : ""}`));
  }

  function header() {
    const chips = Object.entries(data.feeds).map(([name, age]) => {
      const ok = age !== null && age <= (name === "weather" ? 20 : 15);
      return el("span", { class: "chip", style: `display:inline-flex;gap:6px;align-items:center;padding:4px 10px;border-radius:999px;border:1px solid ${ok ? "#24456a" : C.orange};font-size:12px` },
        el("span", { style: `width:8px;height:8px;border-radius:50%;background:${ok ? C.cyan : C.orange}` }), `${name} · ${ago(age)}`);
    });
    return el("div", { style: "display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap;margin-bottom:16px" },
      el("div", {}, el("h1", { style: "margin:0;font-size:24px" }, "Facility"),
        el("div", { class: "small", style: "font-size:13px" }, "Machine room · power meters, liquid cooling loops, room air units and outdoor weather")),
      el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" }, chips));
  }

  function tiles() {
    const p = data.power, o = data.outdoor;
    const pueColor = p.pue === null ? null : p.pue > 1.6 ? C.orange : C.cyan;
    return el("div", { style: "display:flex;flex-wrap:wrap;gap:12px;margin-bottom:16px" },
      tile("PUE now", num(p.pue, 2), "", `24 h median ${num(p.pue_day_median, 2)} · total ÷ IT power`, pueColor),
      tile("Total power", num(p.total_kw, 0), "kW", "whole machine room"),
      tile("IT power", num(p.it_kw, 0), "kW", "nodes, storage and network"),
      tile("Cooling power", num(p.cooling_kw, 0), "kW", `chillers ${num(p.chiller_kw, 0)} · air units ${num(p.air_units_kw, 0)} · pumps ${num(p.pumps_kw, 0)}`),
      tile("Outdoor", num(o.temp_c, 1), "°C", `humidity ${num(o.humidity_pct, 0)}% · Bologna`));
  }

  function loopsCard() {
    const rows = [["Supply water", "supply_c", "°C"], ["Set point", "setpoint_c", "°C"], ["Return water", "return_c", "°C"], ["Rise across the racks", "rise", "°C"], ["Flow", "flow", "(PLC units)"], ["Alarm", "alarm", ""]];
    const value = (l, k) => {
      if (k === "rise") return l.supply_c === null || l.return_c === null ? "–" : `${num(l.return_c - l.supply_c)} °C`;
      if (k === "alarm") {
        const active = ["alarm", "alarm_supply_high", "alarm_return_high", "alarm_flow_low"].filter((a) => l[a] > 0);
        return active.length ? el("span", { style: `color:${C.red};font-weight:700` }, active.includes("alarm_flow_low") ? "flow too low" : "alarm") : el("span", { style: `color:${C.cyan}` }, "none");
      }
      const off = k === "supply_c" && l.supply_c !== null && l.setpoint_c !== null && l.supply_c - l.setpoint_c > 1;
      return el("span", { style: off ? `color:${C.orange};font-weight:700` : null }, `${num(l[k], k === "flow" ? 0 : 1)}${k === "flow" ? "" : " °C"}`);
    };
    return el("section", { class: "card" }, el("h2", { class: "h2" }, "Liquid cooling loops"),
      el("table", { class: "t" }, el("thead", {}, el("tr", {}, el("th", {}, ""), data.loops.map((l) => el("th", {}, l.name)))),
        el("tbody", {}, rows.map(([label, k, unit]) => el("tr", {}, el("td", {}, label, unit && k === "flow" ? el("span", { class: "small", style: "font-size:11px" }, ` ${unit}`) : null), data.loops.map((l) => el("td", {}, value(l, k))))))),
      el("p", { class: "note" }, "Warm-water loops that take heat from the nodes' cold plates. Supply more than 1 °C above its set point is shown in orange."));
  }

  function airCard() {
    const colors = { "free cooling": C.cyan, compressor: C.orange, cooling: C.blue, "little cooling": C.grey, "no reading": C.red };
    return el("section", { class: "card" }, el("h2", { class: "h2" }, "Room air units"),
      el("table", { class: "t" }, el("thead", {}, el("tr", {}, ["Unit", "Air in", "Air out", "Drop", "Fan", "Compressor", "State"].map((h) => el("th", {}, h)))),
        el("tbody", {}, data.air_units.map((u) => el("tr", {}, el("td", {}, u.name), el("td", {}, `${num(u.return_c)} °C`), el("td", {}, `${num(u.supply_c)} °C`), el("td", {}, `${num(u.delta_c)} °C`),
          el("td", {}, `${num(u.fan_pct, 0)}%`), el("td", {}, `${num(u.compressor_pct, 0)}%`),
          el("td", {}, el("span", { style: `color:${colors[u.state]};font-weight:600` }, u.state)))))),
      el("p", { class: "note" }, "Air in is the warm room air the unit draws back; air out is what it supplies under the floor. \"Little cooling\": air leaves within 1 °C of how it came in."));
  }

  function alarmsCard() {
    const a = data.alarms, shown = a.slice(0, 8);
    const by = a.reduce((acc, e) => ((acc[e.loop] = (acc[e.loop] || 0) + 1), acc), {});
    return el("section", { class: "card" }, el("h2", { class: "h2" }, `Loop alarms · last 24 h · ${a.length}`),
      a.length ? el("p", { class: "small", style: "font-size:12px;margin:0 0 8px" }, Object.entries(by).map(([k, v]) => `${k}: ${v}`).join(" · ")) : null,
      el("table", { class: "t" }, el("tbody", {}, shown.length ? shown.map((e) => el("tr", {}, el("td", {}, e.loop), el("td", {}, e.kind),
        el("td", { class: "small", style: "font-size:12px" }, `${hhmm(e.start)}${e.end ? `–${hhmm(e.end)}` : " · still on"}`), el("td", { class: "small", style: "font-size:12px" }, `${e.minutes} min`)))
        : el("tr", {}, el("td", { class: "small" }, "No loop alarms in the last 24 hours.")))),
      a.length > shown.length ? el("p", { class: "note" }, `${a.length - shown.length} earlier alarms not shown.`) : null);
  }

  function requestsCard() {
    const r = data.cooling_requests;
    return el("section", { class: "card" }, el("h2", { class: "h2" }, `Cooling requests from Cassandra · last 24 h · ${r.length}`),
      el("table", { class: "t" }, el("tbody", {}, r.length ? r.slice(0, 8).map((q) => el("tr", {}, el("td", { style: "white-space:nowrap" }, `rack ${q.rack}`),
        el("td", { class: "small", style: "font-size:12px;white-space:nowrap" }, hhmm(q.time)),
        el("td", { class: "small", style: "font-size:12px" }, q.cancelled ? "cancelled by an operator" : q.reason)))
        : el("tr", {}, el("td", { class: "small" }, "No cooling requests in the last 24 hours.")))),
      el("p", { class: "note" }, "Sent when several nodes in one rack warn together, or the rest of the rack is already warm."));
  }

  async function refresh() {
    try { data = await api("/api/facility"); render(); } catch (e) { console.error(e); sec.replaceChildren(el("div", { class: "placeholder" }, "Could not load the facility data.")); }
  }

  function render() {
    if (!data) return;
    if (!data.available) {
      sec.replaceChildren(el("h1", { style: "margin:0 0 8px;font-size:24px" }, "Facility"), el("div", { class: "placeholder" }, "No facility data has been prepared on this server."));
      return;
    }
    const s = data.series;
    sec.replaceChildren(header(), tiles(),
      el("div", { class: "grid", style: "grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-bottom:16px" },
        chart("PUE", [{ name: "PUE", values: s.pue, color: C.cyan }], { digits: 2, legend: false, note: "1.0 would mean every watt goes to IT." }),
        chart("Power", [{ name: "IT", values: s.it_kw, color: C.blue }, { name: "cooling", values: s.cooling_kw, color: C.orange }], { unit: "kW", digits: 0 })),
      el("div", { class: "grid", style: "grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-bottom:16px" },
        loopsCard(),
        chart("Loop water temperatures", [{ name: "Q101 supply", values: s.Q101_supply_c, color: C.cyan }, { name: "Q102 supply", values: s.Q102_supply_c, color: C.blue },
          { name: "Q101 return", values: s.Q101_return_c, color: C.orange, dash: true }, { name: "Q102 return", values: s.Q102_return_c, color: C.red, dash: true }], { unit: "°C" })),
      el("div", { class: "grid", style: "grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-bottom:16px" },
        airCard(),
        chart("Room and nodes", [{ name: "node inlet air (mean)", values: s.node_inlet_c, color: C.violet }, { name: "outdoor", values: s.outdoor_c, color: C.grey, dash: true }], { unit: "°C", note: "Node inlet air is the IPMI ambient sensor, averaged over the nodes reporting." })),
      el("div", { class: "grid", style: "grid-template-columns:repeat(3,minmax(0,1fr));gap:16px" },
        chart("Nodes at or above 75 °C", [{ name: "hot nodes", values: s.hot_nodes, color: C.red }], { digits: 0, legend: false, width: 420, height: 220, note: "Gaps: monitoring feed down." }),
        alarmsCard(), requestsCard()));
  }

  window.Cassandra.tab("facility", { refresh, render });
})();
