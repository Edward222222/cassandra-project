// Model tab (#134): what the models are, how they were checked before they went live, how
// they are doing now, whether today's inputs still look like the training months, and the
// health of this server.
"use strict";
(() => {
  const { el, api, fmtTime } = window.Cassandra;
  const { svg } = window.Charts;
  const C = { cyan: "#2ee6d6", orange: "#ffa733", red: "#ff5d6c", blue: "#6aa8ff", grey: "#7f93ab" };
  const sec = document.getElementById("tab-model");
  let data = null;

  const pct = (v, d = 1) => (v === null || v === undefined || Number.isNaN(v) ? "–" : `${(v * 100).toFixed(d)}%`);
  const num = (v, d = 0) => (v === null || v === undefined || Number.isNaN(v) ? "–" : Number(v).toLocaleString("en-GB", { minimumFractionDigits: d, maximumFractionDigits: d }));
  const card = (title, ...kids) => el("section", { class: "card" }, el("h2", { class: "h2" }, title), ...kids);
  const table = (head, rows) => el("table", { class: "t" }, el("thead", {}, el("tr", {}, head.map((h) => el("th", {}, h)))), el("tbody", {}, rows));

  function modelCard() {
    const c = data.card;
    const fact = (k, v) => el("div", { style: "padding:6px 0;border-bottom:1px solid #1b3553;display:flex;gap:12px" }, el("span", { class: "small", style: "font-size:13px;flex:0 0 150px" }, k), el("span", { style: "font-size:13px" }, v));
    const inputs = el("details", { style: "margin-top:10px" }, el("summary", { style: "cursor:pointer;font-size:13px" }, `Inputs (${c.inputs.length})`),
      el("ul", { style: "margin:8px 0 0;padding-left:18px;font-size:12px;line-height:1.6;color:#a3b8cf" }, c.inputs.map((i) => el("li", {}, i.about))));
    return card("Model card",
      fact("Trained on", c.trained), fact("Kind", c.kind), fact("Outputs", c.outputs.join("; ")),
      fact("Warning threshold", `P(≥75 °C within 15 min) ≥ ${c.warn_threshold}, set in Controls`),
      fact("While running", c.retrained_while_running ? "retrained" : "not retrained; models change only by a new release"), inputs);
  }

  function validationCard() {
    const v = data.validation;
    if (!v) return card("Checked before release", el("p", { class: "small" }, "The tuning-day evaluation is not on this server."));
    const rows = v.rows.map((r) => el("tr", {}, el("td", {}, `${r.horizon_min} min`),
      el("td", {}, `${num(r.error_c, 2)} °C`, el("span", { class: "small", style: "font-size:11px" }, ` (persistence ${num(r.persistence_error_c, 2)})`)),
      el("td", {}, pct(r.recall)), el("td", {}, pct(r.recall_early)), el("td", {}, r.median_lead_min === null ? "–" : `${num(r.median_lead_min)} min`),
      el("td", {}, pct(r.precision)), el("td", {}, num(r.false_alarms_per_day)),
      el("td", { class: "small", style: "font-size:12px" }, `${pct(r.alert70.recall, 0)} · ${pct(r.alert70.precision, 0)} · ${num(r.alert70.false_alarms_per_day)}/day`)));
    return card(`Checked before release · tuning days ${v.period.replace(/^tune \(|\)$/g, "")}`,
      table(["Ahead", "Forecast error", "Events warned", "Warned ≥5 min early", "Median lead", "Precision", "False alarms / day", "Alert at 70 °C (warned · precision · false)"], rows),
      el("p", { class: "note" }, `${num(v.rows[0].events)} crossings of 75 °C on the tuning days. Forecast error: mean absolute error of the predicted GPU temperature; persistence assumes no change. Warnings at the threshold chosen for each horizon on those days. Code at commit ${v.commit}.`));
  }

  function liveCard() {
    const v = data.validation ? data.validation.rows.find((r) => r.horizon_min === 15) : null;
    const line = (label, r) => (r ? el("tr", {}, el("td", {}, label), el("td", {}, pct(r.recall)), el("td", {}, pct(r.recall_early)),
      el("td", {}, r.median_lead_min === null ? "–" : `${num(r.median_lead_min)} min`), el("td", {}, pct(r.precision)), el("td", {}, num(r.false_alarms_per_day)))
      : el("tr", {}, el("td", {}, label), el("td", { colspan: 5, class: "small" }, "no predictions for this period")));
    const L = data.live;
    return card("How the warnings are doing now",
      table(["Period", "Events warned", "Warned ≥5 min early", "Median lead", "Precision", "False alarms / day"], [
        line("Today so far", L.today && L.today.cassandra), line("Last 7 days", L["7d"] && L["7d"].cassandra),
        v ? el("tr", { style: "color:#a3b8cf" }, el("td", {}, "Tuning days (15 min)"), el("td", {}, pct(v.recall)), el("td", {}, pct(v.recall_early)), el("td", {}, `${num(v.median_lead_min)} min`), el("td", {}, pct(v.precision)), el("td", {}, num(v.false_alarms_per_day))) : null]),
      el("p", { class: "note" }, "Warnings at the operator threshold, judged the same way as History: an event is warned if a warning came within the 15 minutes before it crossed 75 °C. Only data up to now is used."));
  }

  function calibrationCard() {
    const c = data.calibration;
    if (!c) return card("Calibration", el("p", { class: "small" }, "No predictions with known outcomes for the last day."));
    const W = 420, H = 300, L = 46, B = 36, T = 12, R = 12, pw = W - L - R, ph = H - T - B;
    const x = (v) => L + pw * v, y = (v) => T + ph * (1 - v);
    const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: "100%", role: "img", "aria-label": "Predicted chance against how often nodes really reached 75 °C" });
    for (const v of [0, 0.25, 0.5, 0.75, 1]) {
      s.append(svg("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: "#1d3a5c" }), svg("text", { x: L - 6, y: y(v) + 4, fill: "#a3b8cf", "font-size": 10, "text-anchor": "end" }, `${v * 100}%`),
        svg("text", { x: x(v), y: H - 20, fill: "#a3b8cf", "font-size": 10, "text-anchor": "middle" }, `${v * 100}%`));
    }
    s.append(svg("line", { x1: x(0), y1: y(0), x2: x(1), y2: y(1), stroke: C.grey, "stroke-dasharray": "5 4" }),
      svg("text", { x: x(0.1), y: y(0.3), fill: C.grey, "font-size": 10 }, "perfect calibration"),
      svg("text", { x: (W + L) / 2, y: H - 4, fill: "#a3b8cf", "font-size": 11, "text-anchor": "middle" }, "Predicted chance of reaching 75 °C within 15 min"));
    const pts = c.bands.filter((b) => b.n > 0);
    s.append(svg("path", { d: pts.map((b, k) => `${k ? "L" : "M"}${x(b.predicted).toFixed(1)} ${y(b.observed).toFixed(1)}`).join(""), fill: "none", stroke: C.cyan, "stroke-width": 2 }));
    for (const b of pts) {
      s.append(svg("circle", { cx: x(b.predicted), cy: y(b.observed), r: 3 + Math.min(6, Math.log10(b.n)), fill: C.cyan, opacity: 0.85 },
        svg("title", {}, `${pct(b.from, 0)}–${pct(b.to, 0)}: predicted ${pct(b.predicted)}, reached ${pct(b.observed)} of ${num(b.n)} node-minutes`)));
    }
    return card("Calibration · last day with known outcomes", s,
      table(["Predicted", "Node-minutes", "Mean predicted", "Really reached 75 °C"], c.bands.map((b) => el("tr", {}, el("td", {}, `${pct(b.from, 0)}–${pct(b.to, 0)}`), el("td", {}, num(b.n)), el("td", {}, pct(b.predicted)), el("td", {}, pct(b.observed))))),
      el("p", { class: "note" }, `${fmtTime(c.from, { day: "numeric", month: "short" })} to ${fmtTime(c.to, { day: "numeric", month: "short" })}: the latest 15 minutes are left out until their outcome is known. Points on the dashed line mean a predicted 30% comes true 30% of the time.`));
  }

  function driftCard() {
    const badge = (psi) => {
      if (psi === null) return el("span", { class: "small" }, "not enough data");
      const [t, c] = psi < 0.1 ? ["stable", C.cyan] : psi < 0.25 ? ["some change", C.orange] : ["large change", C.red];
      return el("span", { style: `color:${c};font-weight:600` }, `${psi.toFixed(2)} · ${t}`);
    };
    const q = (v) => (v ? v.map((x) => num(x, 1)).join(" / ") : "–");
    return card("Inputs against the training months",
      table(["Input", "Training (25 / 50 / 75%)", "Last 24 h (25 / 50 / 75%)", "Stability index"], data.drift.map((r) => el("tr", {}, el("td", {}, r.label), el("td", {}, q(r.training)), el("td", {}, q(r.now)), el("td", {}, badge(r.psi))))),
      el("p", { class: "note" }, "Population stability index of each input over the last 24 hours against 1 Oct 2021 to 10 Jan 2022, on one node per rack every 10 minutes. Under 0.1 stable; 0.1–0.25 some change; over 0.25 a large change, worth checking the calibration above before trusting the warnings as much."));
  }

  function systemCard() {
    const s = data.system;
    const row = (k, v, warn) => el("tr", {}, el("td", { class: "small", style: "font-size:13px" }, k), el("td", { style: warn ? `color:${C.orange};font-weight:600` : null }, v));
    return card("System",
      el("table", { class: "t" }, el("tbody", {},
        row("Clock (UTC)", fmtTime(s.clock, { day: "numeric", month: "short" })),
        row("Rule engine up to", s.rules_up_to ? fmtTime(s.rules_up_to) : "not started", s.rules_lag_min > 2),
        row("Rule engine lag", s.rules_lag_min === null ? "–" : `${s.rules_lag_min} min`, s.rules_lag_min > 2),
        row("Predictions", s.predictions, s.predictions !== "available"),
        row("Decisions stored", num(s.decisions_stored)),
        row("Database", s.database_mb === null ? "in memory" : `${num(s.database_mb, 1)} MB`),
        row("Server started", `${fmtTime(s.server_started, { day: "numeric", month: "short" })} · up ${s.uptime_min < 120 ? `${s.uptime_min} min` : `${Math.round(s.uptime_min / 60)} h`}`),
        row("Version", s.version))));
  }

  async function refresh() {
    try { data = await api("/api/model"); render(); } catch (e) { console.error(e); sec.replaceChildren(el("div", { class: "placeholder" }, "Could not load model health.")); }
  }

  function render() {
    if (!data) return;
    sec.replaceChildren(
      el("div", { style: "margin-bottom:16px" }, el("h1", { style: "margin:0;font-size:24px" }, "Model and system health"),
        el("div", { class: "small", style: "font-size:13px" }, `What the models are, how they were checked, and how they are doing up to ${fmtTime(data.time)}`)),
      el("div", { class: "grid", style: "grid-template-columns:minmax(0,1fr) minmax(0,1.6fr);gap:16px;margin-bottom:16px" }, modelCard(), validationCard()),
      el("div", { class: "grid", style: "grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:16px;margin-bottom:16px" }, el("div", { style: "display:flex;flex-direction:column;gap:16px" }, liveCard(), driftCard()), calibrationCard()),
      el("div", { class: "grid", style: "grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:16px" }, systemCard(),
        card("Nodes reporting now", el("table", { class: "t" }, el("tbody", {}, Object.entries(data.system.sensors).map(([k, v]) => el("tr", {},
          el("td", { class: "small", style: "font-size:13px" }, k), el("td", { style: v < 0.9 ? `color:${C.orange};font-weight:600` : null }, pct(v)))))),
          el("p", { class: "note" }, "Share of the 980 nodes with a reading this minute. Fleet shows which nodes are silent."))));
  }

  window.Cassandra.tab("model", { refresh, render });
})();
