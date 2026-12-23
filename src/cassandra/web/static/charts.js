// Small SVG charts shared by the tabs. Built with DOM calls, never innerHTML.
"use strict";

const SVGNS = "http://www.w3.org/2000/svg";

function svg(tag, attrs = {}, ...kids) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) e.setAttribute(k, v);
  for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false) e.append(k.nodeType ? k : document.createTextNode(String(k)));
  return e;
}

function pathOf(values, x, y) {
  let d = "", pen = false;
  values.forEach((v, i) => {
    if (v === null || v === undefined || Number.isNaN(v)) { pen = false; return; }
    d += `${pen ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`;
    pen = true;
  });
  return d;
}

// A line chart over n time steps (plus `ahead` steps of future space on the right).
// series: [{values, color, width, dash, opacity}]; hlines: [{y, color, label}];
// points: [{i, y, color, label}] (i may be past n - 1, into the space ahead);
// labels: [{i, text}] on the x axis; now: index of the current minute.
function lineChart({ n, ahead = 0, width = 900, height = 280, yMin, yMax, yTicks = [],
  series = [], hlines = [], points = [], labels = [], now = null, fmtY = (v) => v, aria = "" }) {
  const L = 44, R = 12, T = 12, B = 26, pw = width - L - R, ph = height - T - B;
  const x = (i) => L + pw * i / Math.max(1, n - 1 + ahead);
  const y = (v) => T + ph - ph * (v - yMin) / (yMax - yMin);
  const s = svg("svg", { viewBox: `0 0 ${width} ${height}`, width: "100%", role: "img", "aria-label": aria });
  for (const v of yTicks) {
    s.append(svg("line", { x1: L, x2: width - R, y1: y(v), y2: y(v), stroke: "#1d3a5c" }),
      svg("text", { x: L - 6, y: y(v) + 4, fill: "#a3b8cf", "font-size": 10, "text-anchor": "end" }, fmtY(v)));
  }
  if (ahead > 0) s.append(svg("rect", { x: x(n - 1), y: T, width: x(n - 1 + ahead) - x(n - 1), height: ph, fill: "#ffffff08" }));
  for (const h of hlines) {
    s.append(svg("line", { x1: L, x2: width - R, y1: y(h.y), y2: y(h.y), stroke: h.color, "stroke-dasharray": "5 4" }));
    if (h.label) s.append(svg("text", { x: width - R - 2, y: y(h.y) - 5, fill: h.color, "font-size": 10, "text-anchor": "end" }, h.label));
  }
  for (const l of labels) s.append(svg("text", { x: x(l.i), y: height - 8, fill: "#a3b8cf", "font-size": 10, "text-anchor": l.anchor || "middle" }, l.text));
  for (const se of series) {
    s.append(svg("path", { d: pathOf(se.values, x, y), fill: "none", stroke: se.color, "stroke-width": se.width || 1.6,
      "stroke-dasharray": se.dash || null, opacity: se.opacity || null }));
  }
  if (points.length) {
    const d = points.map((p, k) => `${k ? "L" : "M"}${x(p.i).toFixed(1)} ${y(p.y).toFixed(1)}`).join("");
    s.append(svg("path", { d, fill: "none", stroke: points[points.length - 1].color, "stroke-width": 2.2 }));
    for (const p of points.slice(1)) {
      s.append(svg("circle", { cx: x(p.i), cy: y(p.y), r: 4, fill: p.color }));
      if (p.label) s.append(svg("text", { x: x(p.i), y: y(p.y) + 18, fill: p.color, "font-size": 11, "text-anchor": "middle" }, p.label));
    }
  }
  if (now !== null) {
    s.append(svg("line", { x1: x(now), x2: x(now), y1: T, y2: T + ph, stroke: "#fff", opacity: 0.7 }),
      svg("text", { x: x(now) - 4, y: T + 12, fill: "#fff", "font-size": 11, "text-anchor": "end" }, "Now"));
  }
  return s;
}

// A tiny trend line for a sensor card.
function spark(values, color, width = 240, height = 52) {
  const good = values.filter((v) => v !== null);
  const s = svg("svg", { viewBox: `0 0 ${width} ${height}`, width: "100%", "aria-hidden": "true" });
  if (!good.length) return s;
  let lo = Math.min(...good), hi = Math.max(...good);
  if (lo === hi) { lo -= 1; hi += 1; }
  s.append(svg("path", { d: pathOf(values, (i) => width * i / Math.max(1, values.length - 1), (v) => 4 + (height - 8) * (1 - (v - lo) / (hi - lo))),
    fill: "none", stroke: color, "stroke-width": 1.5 }));
  return s;
}

// Vertical bars over categories, side by side or stacked.
// series: [{values, color, name}]; labels: one per bar, shown every `every` bars.
function barChart({ labels, series, stacked = false, width = 640, height = 220, every = 1, fmtY = (v) => Math.round(v).toLocaleString("en-GB"), aria = "" }) {
  const L = 48, R = 8, T = 10, B = 26, pw = width - L - R, ph = height - T - B, n = labels.length;
  const totals = labels.map((_, i) => (stacked ? series.reduce((a, s) => a + (s.values[i] || 0), 0) : Math.max(...series.map((s) => s.values[i] || 0))));
  const ymax = Math.max(1, ...totals) * 1.08;
  const s = svg("svg", { viewBox: `0 0 ${width} ${height}`, width: "100%", role: "img", "aria-label": aria });
  for (let k = 0; k <= 4; k++) {
    const v = ymax * k / 4, y = T + ph - ph * k / 4;
    s.append(svg("line", { x1: L, x2: width - R, y1: y, y2: y, stroke: "#1d3a5c" }), svg("text", { x: L - 6, y: y + 4, fill: "#a3b8cf", "font-size": 10, "text-anchor": "end" }, fmtY(v)));
  }
  const slot = pw / n;
  labels.forEach((lab, i) => {
    let base = 0;
    series.forEach((se, k) => {
      const v = se.values[i] || 0, h = ph * v / ymax;
      let x, w, y;
      if (stacked) { x = L + slot * i + slot * 0.12; w = slot * 0.76; y = T + ph - ph * (base + v) / ymax; base += v; }
      else { w = slot * 0.76 / series.length; x = L + slot * i + slot * 0.12 + w * k; y = T + ph - h; }
      s.append(svg("rect", { x, y, width: Math.max(w - 1, 1), height: Math.max(h, 0), fill: se.color }, svg("title", {}, `${lab}${se.name ? " · " + se.name : ""}: ${fmtY(v)}`)));
    });
    if (i % every === 0) s.append(svg("text", { x: L + slot * i + slot / 2, y: height - 8, fill: "#a3b8cf", "font-size": 10, "text-anchor": "middle" }, lab));
  });
  return s;
}

window.Charts = { svg, lineChart, spark, barChart };
