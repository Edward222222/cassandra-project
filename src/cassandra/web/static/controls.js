// Controls tab (#131): control mode, operator limits, exclusions, maintenance and notifications.
"use strict";
(() => {
  const { el, api, fmtTime } = window.Cassandra;
  const { svg } = window.Charts;
  const C = { cyan: "#2ee6d6", orange: "#ffa733", red: "#ff5d6c", blue: "#6aa8ff" };
  const MODES = [
    ["monitor", "Monitor only", "Warnings only. The rules record what they would have done, but never hold a node or request cooling."],
    ["advisory", "Advisory", "The rules propose actions; nothing is applied until an operator approves it (within 15 minutes)."],
    ["automatic", "Automatic within limits", "The rules hold nodes and request cooling on their own, within the limits below."],
  ];
  // [key, label, unit, help, range, step]
  const FIELDS = {
    Triggers: [
      ["warn_threshold", "Warning threshold", "chance", "Warn when P(≥75 °C within 15 min) reaches this value.", "between 0 and 1", 0.01],
      ["persist_min", "Warning persistence", "min", "Consecutive minutes above threshold before acting.", "1 or more", 1],
      ["job_start_threshold", "Job-start hold threshold", "chance", "Hold the node if a new job's P(≥75 °C in its first hour) exceeds this.", "between 0 and 1", 0.01]],
    "Action limits": [
      ["hold_min", "Hold duration", "min", "No new jobs scheduled on the node for this period.", "1 up to the maximum hold", 1],
      ["max_hold_min", "Maximum hold", "min", "Upper bound on any single hold.", "up to 240", 1],
      ["max_holds_per_hour", "Hold rate limit", "per hour", "Machine-wide. Triggers beyond this are flagged only.", "0 or more", 1],
      ["max_held_share", "Max held share", "of 980", "0.05 = 49 nodes on hold at once.", "0 to 0.25", 0.01],
      ["cooldown_min", "Cool-down", "min", "Minimum gap between actions on the same node or rack.", "0 or more", 1]],
    "Rack escalation and exemptions": [
      ["rack_alarm_nodes", "Rack escalation · warning nodes", "nodes", "At or above this count in one rack, request cooling instead of holding.", "2 or more", 1],
      ["rack_hot_c", "Rack escalation · rack mean", "°C", "Or when the rest of the rack averages at least this.", "any temperature", 0.5],
      ["protected_qos", "Exempt QoS", "", "Jobs in these QoS classes are never delayed (comma-separated, blank for none).", "QoS numbers from the job table", null]],
  };
  const NOTIFY = [["rack_cooling", "Cooling requested for a rack"], ["limit_reached", "A limit stopped an action (flag)"], ["feed_down", "Monitoring feed down"], ["node_down", "Node down in Nagios"]];
  const sec = document.getElementById("tab-controls");
  let data = null, tuning = null, draft = {}, message = null;

  const input = (attrs) => el("input", { ...attrs, style: `background:#0a1628;border:1px solid #24456a;border-radius:7px;padding:8px;font-size:14px;${attrs.style || ""}` });
  const post = (url, body, method = "POST") => window.Cassandra.send(url, method, body);
  async function act(fn, ok) {
    try { await fn(); message = { ok: true, text: ok }; } catch (e) { message = { ok: false, text: e.message }; }
    await refresh(); window.Cassandra.state.status && setTimeout(() => (message = null), 6000);
  }

  function modeCard() {
    return el("section", { class: "card", style: "margin-bottom:16px" },
      el("h2", { class: "h2" }, "Control level"),
      el("div", { class: "grid", style: "grid-template-columns:repeat(3,minmax(0,1fr))" }, MODES.map(([k, name, text]) => {
        const on = data.mode === k;
        const b = el("button", { "aria-pressed": on ? "true" : "false", style: `text-align:left;cursor:pointer;border-radius:10px;padding:14px;border:1.5px solid ${on ? C.cyan : "#24456a"};background:${on ? "#0f3d3a" : "#16304f"}` },
          el("div", { style: `font-weight:700;font-size:15px;color:${on ? C.cyan : "#eef5ff"}` }, name, on ? " · active" : ""), el("div", { class: "small", style: "font-size:12px;margin-top:4px" }, text));
        b.addEventListener("click", () => { if (!on) act(() => post(`/api/controls/mode/${k}`), `Control level set to ${name}.`); });
        return b;
      })),
      el("p", { class: "note" }, "Changing the level is logged. The 75 °C threshold alert runs independently and cannot be disabled here."));
  }

  function limitsCard() {
    const lim = { ...data.limits, ...draft };
    const groups = Object.entries(FIELDS).map(([title, fields]) => el("div", {},
      el("h2", { class: "h2", style: "margin:10px 0 8px" }, title),
      el("div", { class: "grid", style: "grid-template-columns:repeat(3,minmax(0,1fr));gap:10px" }, fields.map(([key, label, unit, help, range, step]) => {
        const value = key === "protected_qos" ? (lim[key] || []).join(", ") : lim[key];
        const i = input({ value, type: step ? "number" : "text", step: step || null, style: "width:110px", "aria-label": label });
        i.addEventListener("input", () => {
          draft[key] = key === "protected_qos" ? i.value.split(",").map((s) => s.trim()).filter(Boolean).map(Number) : Number(i.value);
          const save = document.getElementById("save-limits"); if (save) save.disabled = false;
        });
        const changed = key in draft && JSON.stringify(draft[key]) !== JSON.stringify(data.limits[key]);
        return el("label", { class: "card", style: `display:flex;flex-direction:column;gap:6px;padding:14px${changed ? ";border-color:#ffa733" : ""}` },
          el("span", { style: "font-size:13px;font-weight:600" }, label),
          el("span", { style: "display:flex;align-items:center;gap:8px" }, i, el("span", { class: "small", style: "font-size:13px" }, unit)),
          el("span", { class: "small", style: "font-size:12px;line-height:1.45" }, help), el("span", { class: "small", style: "font-size:11px" }, `Range: ${range}`));
      }))));
    const save = el("button", { class: "btn", id: "save-limits", disabled: Object.keys(draft).length ? null : true }, "Save limits");
    save.addEventListener("click", () => act(async () => { await post("/api/controls/limits", draft); draft = {}; }, "Limits saved. They apply from the next minute."));
    const restore = el("button", { class: "btn ghost" }, "Restore tuned values");
    restore.addEventListener("click", () => { if (tuning) { draft = { ...tuning.chosen }; render(); } });
    const discard = el("button", { class: "btn ghost", disabled: Object.keys(draft).length ? null : true }, "Discard changes");
    discard.addEventListener("click", () => { draft = {}; render(); });
    return el("section", { style: "flex:999 1 720px;display:flex;flex-direction:column;gap:6px" },
      el("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px" }, el("h2", { style: "margin:0;font-size:18px" }, "Operator limits"),
        el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" }, discard, restore, save)),
      groups, el("p", { class: "note" }, "Validated and enforced on the server. Changes apply from the next minute and are logged with user and timestamp. Models are not retrained at runtime."));
  }

  function tuningCard() {
    if (!tuning) return null;
    const W = 520, H = 280, L = 50, B = 34;
    const xs = tuning.settings.map((s) => s.waited_share * 100), ys = tuning.settings.map((s) => s.acted_share * 100);
    const xa = Math.floor(Math.min(...xs) * 10) / 10 - 0.05, xb = Math.ceil(Math.max(...xs) * 10) / 10 + 0.05, ya = Math.floor(Math.min(...ys)) - 1, yb = Math.ceil(Math.max(...ys)) + 1;
    const px = (v) => L + (W - L - 12) * (v - xa) / (xb - xa), py = (v) => 10 + (H - B - 10) * (1 - (v - ya) / (yb - ya));
    const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: "100%", role: "img", "aria-label": "Rule settings on the tuning days" });
    for (let v = Math.ceil(ya); v <= yb; v += 2) s.append(svg("line", { x1: L, x2: W - 12, y1: py(v), y2: py(v), stroke: "#1d3a5c" }), svg("text", { x: L - 6, y: py(v) + 4, fill: "#a3b8cf", "font-size": 10, "text-anchor": "end" }, `${v}%`));
    for (let k = 0; k <= 4; k++) { const v = xa + (xb - xa) * k / 4; s.append(svg("text", { x: px(v), y: H - 16, fill: "#a3b8cf", "font-size": 10, "text-anchor": "middle" }, `${v.toFixed(2)}%`)); }
    s.append(svg("text", { x: (W + L) / 2, y: H - 2, fill: "#a3b8cf", "font-size": 11, "text-anchor": "middle" }, "Job starts delayed"));
    const colors = { 1: C.cyan, 2: C.orange, 3: C.blue };
    tuning.settings.forEach((t, k) => {
      const chosen = t.persist_min === tuning.chosen.persist_min && t.job_start_threshold === tuning.chosen.job_start_threshold;
      s.append(svg("circle", { cx: px(xs[k]), cy: py(ys[k]), r: chosen ? 7 : 5, fill: colors[t.persist_min], stroke: chosen ? "#fff" : null, "stroke-width": 2 }, svg("title", {}, `persistence ${t.persist_min} min, job-start ${t.job_start_threshold}: ${ys[k].toFixed(1)}% actioned, ${xs[k].toFixed(2)}% delayed`)),
        svg("text", { x: px(xs[k]) + 8, y: py(ys[k]) - 6, fill: "#a3b8cf", "font-size": 10 }, t.job_start_threshold.toFixed(1)));
    });
    return el("section", { class: "card" }, el("h2", { class: "h2" }, "Tuning results · 1–10 Jan 2022"),
      el("div", { style: "display:flex;gap:14px;font-size:12px;color:#a3b8cf" }, [[1, C.cyan], [2, C.orange], [3, C.blue]].map(([p, c]) => el("span", { style: "display:flex;align-items:center;gap:6px" }, el("span", { style: `width:10px;height:10px;border-radius:50%;background:${c}` }), `persistence ${p} min`))),
      s, el("p", { class: "note" }, `Labels: job-start hold threshold. Ringed: selected setting, most events actioned with <${(tuning.max_waited_share * 100).toFixed(0)}% of job starts delayed.`));
  }

  function activeCard() {
    const a = data.active;
    const { reasonButton } = window.Cassandra;
    const small = { style: "padding:5px 9px;font-size:12px" };
    const rows = a.holds.map((h) => el("tr", {}, el("td", {}, el("a", { href: `#live?node=${h.node}` }, `node ${h.node}`)), el("td", {}, "hold"), el("td", {}, `until ${fmtTime(h.until)}`),
      el("td", {}, reasonButton("Release", "reason", (why) => act(() => post(`/api/overrides/hold/${h.node}/release?reason=${encodeURIComponent(why)}`), `Hold on node ${h.node} released.`), small))))
      .concat(a.cooling.map((c) => el("tr", {}, el("td", {}, `rack ${c.rack}`), el("td", {}, "cooling request"), el("td", {}, `since ${fmtTime(c.time)}`),
        el("td", {}, reasonButton("Cancel", "reason", (why) => act(() => post(`/api/overrides/cooling/${c.rack}/cancel?reason=${encodeURIComponent(why)}`), `Cooling request for rack ${c.rack} cancelled.`), small)))));
    const decide = (q, how) => {
      const b = el("button", { class: how === "approve" ? "btn" : "btn ghost", ...small }, how === "approve" ? "Approve" : "Dismiss");
      b.addEventListener("click", () => act(() => post(`/api/overrides/proposals/${q.id}/${how}`), how === "approve" ? "Approved and applied." : "Proposal dismissed."));
      return b;
    };
    const queue = data.queue.map((q) => el("tr", {}, el("td", { style: "white-space:nowrap" }, q.node === null ? `rack ${q.rack}` : el("a", { href: `#live?node=${q.node}` }, `node ${q.node}`)),
      el("td", {}, q.action === "hold node" ? "proposed hold" : "proposed cooling", el("br"), el("span", { class: "small", style: "font-size:11px" }, `expires ${fmtTime(new Date((new Date(data.time)).getTime() + (q.expires - data.minute) * 60e3).toISOString())}`)),
      el("td", { class: "small", style: "font-size:12px" }, q.reason), el("td", { style: "white-space:nowrap" }, decide(q, "approve"), " ", decide(q, "dismiss"))));
    return el("section", { class: "card" }, el("h2", { class: "h2" }, "Active actions"),
      el("table", { class: "t" }, el("tbody", {}, rows.length ? rows : el("tr", {}, el("td", { class: "small" }, "No holds or cooling requests in force.")))),
      data.mode === "advisory" ? el("div", {}, el("h2", { class: "h2", style: "margin-top:14px" }, `Approval queue · ${data.queue.length}`),
        el("table", { class: "t" }, el("tbody", {}, queue.length ? queue : el("tr", {}, el("td", { class: "small" }, "Nothing waiting for approval."))))) : null);
  }

  function exclusionsCard() {
    const node = input({ type: "number", min: 0, max: 979, placeholder: "node", style: "width:90px" });
    const reason = input({ placeholder: "reason, e.g. firmware update", style: "flex:1 1 160px" });
    const dur = el("select", { style: "background:#0a1628;border:1px solid #24456a;border-radius:7px;padding:8px" }, [["60", "1 hour"], ["240", "4 hours"], ["1440", "1 day"], ["", "until removed"]].map(([v, t]) => el("option", { value: v }, t)));
    const add = el("button", { class: "btn" }, "Exclude");
    add.addEventListener("click", () => act(() => post(`/api/controls/exclusions/${node.value}?reason=${encodeURIComponent(reason.value)}${dur.value ? `&minutes=${dur.value}` : ""}`), `Node ${node.value} excluded.`));
    const rows = data.exclusions.map((e) => {
      const rm = el("button", { class: "btn ghost", style: "padding:5px 9px;font-size:12px" }, "Remove");
      rm.addEventListener("click", () => act(() => post(`/api/controls/exclusions/${e.node}`, null, "DELETE"), `Node ${e.node} back under Cassandra.`));
      return el("tr", {}, el("td", {}, el("a", { href: `#live?node=${e.node}` }, `node ${e.node}`)), el("td", { class: "small", style: "font-size:12px" }, e.reason), el("td", { class: "small", style: "font-size:12px" }, e.until ? `until ${fmtTime(e.until, { day: "numeric", month: "short" })}` : "until removed"), el("td", {}, rm));
    });
    const nagios = data.out_of_service;
    return el("section", { class: "card" }, el("h2", { class: "h2" }, "Node exclusions"),
      el("div", { style: "display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px" }, node, reason, dur, add),
      el("table", { class: "t" }, el("tbody", {}, rows.length ? rows : el("tr", {}, el("td", { class: "small" }, "No nodes excluded by operators.")))),
      el("p", { class: "note" }, `Also left alone automatically: ${nagios.length} nodes drained or down in Nagios${nagios.length ? ` (${nagios.slice(0, 12).join(", ")}${nagios.length > 12 ? ", …" : ""})` : ""}.`));
  }

  function maintenanceCard() {
    const now = new Date(data.time), iso = (d) => d.toISOString().slice(0, 16);
    const start = input({ type: "datetime-local", value: iso(now) }), end = input({ type: "datetime-local", value: iso(new Date(now.getTime() + 2 * 3600e3)) });
    const rack = input({ type: "number", min: 0, max: 48, placeholder: "all", style: "width:80px" });
    const reason = input({ placeholder: "reason", style: "flex:1 1 140px" });
    const add = el("button", { class: "btn" }, "Schedule");
    add.addEventListener("click", () => act(() => post(`/api/controls/maintenance?start=${start.value}:00Z&end=${end.value}:00Z&reason=${encodeURIComponent(reason.value)}${rack.value !== "" ? `&rack=${rack.value}` : ""}`), "Maintenance window scheduled."));
    const rows = data.maintenance.map((w) => {
      const rm = el("button", { class: "btn ghost", style: "padding:5px 9px;font-size:12px" }, "Remove");
      rm.addEventListener("click", () => act(() => post(`/api/controls/maintenance/${w.id}`, null, "DELETE"), "Maintenance window removed."));
      return el("tr", {}, el("td", {}, w.rack === null ? "whole machine" : `rack ${w.rack}`), el("td", { class: "small", style: "font-size:12px" }, `${fmtTime(w.start, { day: "numeric", month: "short" })} – ${fmtTime(w.end, { day: "numeric", month: "short" })}${w.active ? " · active now" : ""}`), el("td", { class: "small", style: "font-size:12px" }, w.reason), el("td", {}, rm));
    });
    return el("section", { class: "card" }, el("h2", { class: "h2" }, "Maintenance windows"),
      el("div", { style: "display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;align-items:center" }, start, el("span", { class: "small" }, "to"), end, rack, reason, add),
      el("table", { class: "t" }, el("tbody", {}, rows.length ? rows : el("tr", {}, el("td", { class: "small" }, "No maintenance scheduled.")))),
      el("p", { class: "note" }, "Times in UTC. During a window Cassandra takes no action in its scope; warnings still show."));
  }

  function notifyCard() {
    return el("section", { class: "card" }, el("h2", { class: "h2" }, "Notifications"),
      NOTIFY.map(([k, label]) => {
        const cb = el("input", { type: "checkbox", checked: data.notify[k] ? true : null });
        cb.addEventListener("change", () => act(() => post("/api/controls/notify", { [k]: cb.checked }), "Notification rules saved."));
        return el("label", { style: "display:flex;gap:8px;align-items:center;padding:5px 0;font-size:13px" }, cb, label);
      }),
      el("p", { class: "note" }, "Delivered to the alert inbox. Email and chat delivery are not connected in this deployment."));
  }

  async function refresh() {
    try {
      [data, tuning] = await Promise.all([api("/api/controls"), tuning ? Promise.resolve(tuning) : api("/api/tuning")]);
      render();
    } catch (e) { console.error(e); sec.replaceChildren(el("div", { class: "placeholder" }, "Could not load the controls.")); }
  }

  function render() {
    if (!data) return;
    sec.replaceChildren(...[
      el("div", { style: "margin-bottom:16px" }, el("h1", { style: "margin:0;font-size:24px" }, "Controls"),
        el("div", { class: "small", style: "font-size:13px" }, "Operator limits for automated actions · validated and enforced server-side · read-only for viewers")),
      message ? el("div", { role: "status", class: "card", style: `margin-bottom:16px;border-color:${message.ok ? C.cyan : C.red};color:${message.ok ? C.cyan : "#ffb3bb"}` }, message.text) : null,
      modeCard(),
      el("div", { style: "display:flex;flex-wrap:wrap;gap:16px;margin-bottom:16px" }, limitsCard(),
        el("aside", { style: "flex:1 1 420px;display:flex;flex-direction:column;gap:16px" }, tuningCard(), activeCard())),
      el("div", { class: "grid", style: "grid-template-columns:repeat(3,minmax(0,1fr));gap:16px" }, exclusionsCard(), maintenanceCard(), notifyCard())].filter(Boolean));
  }

  window.Cassandra.tab("controls", { refresh: () => { if (!Object.keys(draft).length) refresh(); }, render });
})();
