// Data hall 3D (#133): the 49 racks and 980 nodes of Marconi100 in 3D, coloured by any
// reading, with holds, warnings and cooling requests marked. Live by default; the timeline
// below looks back up to a week, and the hall shows that minute until you return to live.
// Runs on the bundled three.js (static/vendor, MIT licence); renders only when something
// changes, so an idle tab costs nothing.
import * as THREE from "three";
import { OrbitControls } from "/static/vendor/OrbitControls.js";

const { el, api, fmtTemp, fmtTime } = window.Cassandra;
const sec = document.getElementById("tab-hall");

// Same floor layout as Fleet: [column, row] per rack, rows A, B, C.
const RACKS = [[21,2],[20,2],[19,2],[18,2],[17,2],[16,2],[15,2],[14,2],[13,2],[12,2],[11,2],[10,2],[9,2],[8,2],[7,2],[6,2],[5,2],[4,2],
  [20,6],[19,6],[18,6],[17,6],[16,6],[15,6],[14,6],[12,6],[11,6],[10,6],[9,6],[7,6],[6,6],[5,6],[4,6],
  [20,10],[19,10],[18,10],[17,10],[16,10],[15,10],[14,10],[13,10],[12,10],[11,10],[10,10],[9,10],[7,10],[6,10],[5,10],[4,10]];
const ROW = { 2: "A", 6: "B", 10: "C" };
const STOPS = [[0, [18, 58, 107]], [0.3, [31, 143, 191]], [0.5, [63, 209, 166]], [0.68, [242, 212, 59]], [0.82, [255, 138, 42]], [1, [255, 46, 77]]];
const STOPS_CB = [[0, [40, 30, 110]], [0.35, [60, 110, 200]], [0.6, [120, 180, 220]], [0.8, [240, 170, 60]], [1, [215, 95, 0]]];
const C = { cyan: "#2ee6d6", orange: "#ffa733", red: "#ff5d6c", blue: "#6aa8ff", none: "#2a3646", white: "#ffffff" };
const MODES = {
  temp: { label: "GPU temp", key: "gpu0_core_temp", lo: 25, hi: 80, fmt: (v) => fmtTemp(v) },
  warn: { label: "Warning", key: "warn15", lo: 0, hi: 1, fmt: (v) => v.toFixed(2) },
  power: { label: "Power", key: "total_power", lo: 300, hi: 1500, fmt: (v) => `${Math.round(v)} W` },
  fan: { label: "Fan", key: "fan0_0", lo: 2000, hi: 10000, fmt: (v) => `${Math.round(v)} rpm` },
  inlet: { label: "Inlet air", key: "ambient", lo: 15, hi: 32, fmt: (v) => fmtTemp(v) },
  actions: { label: "Actions", key: null },
};
const CAMERAS = {
  overview: { label: "Overview", pos: [-2.2, 7.2, 11.6], target: [5.4, 0.7, 3.0] },
  ab: { label: "Aisle A–B", pos: [-1.6, 1.7, 1.55], target: [11, 1.0, 1.55] },
  bc: { label: "Aisle B–C", pos: [-1.6, 1.7, 4.55], target: [11, 1.0, 4.55] },
  plan: { label: "Plan", pos: [5.2, 17, 3.01], target: [5.2, 0, 3.0] },
};
const SPANS = ["1h", "6h", "24h", "7d"];
// metres: a rack is 0.6 wide, 1.2 deep, 2 high; 20 nodes of 2U each
const RW = 0.6, RD = 1.2, RH = 2.0, SLOT = 0.089, BASE = 0.12, ROW_Z = { 2: 0, 6: 3.0, 10: 6.0 };
const rackX = (r) => (21 - RACKS[r][0]) * 0.62;
const rackZ = (r) => ROW_Z[RACKS[r][1]];
const slotY = (s) => BASE + SLOT * (s + 0.5);

const view = { mode: "temp", camera: "overview", skyline: true, xray: false, span: "24h", at: null, selected: null, hover: null };
let data = null, three = null, busy = false;

function ramp(t) {
  const stops = document.documentElement.classList.contains("cb") ? STOPS_CB : STOPS;
  t = Math.max(0, Math.min(1, t));
  for (let k = 1; k < stops.length; k++) {
    if (t <= stops[k][0]) {
      const [a, ca] = stops[k - 1], [b, cb] = stops[k], f = (t - a) / (b - a);
      return ca.map((v, i) => Math.round(v + (cb[i] - v) * f));
    }
  }
  return stops[stops.length - 1][1];
}
const rgb = (a) => `rgb(${a.join(",")})`;

function nodeColor(n) {
  const held = data._held.has(n), warn = data.warn15 && data.warn15[n] !== null && data.warn15[n] >= data.warn_threshold;
  if (view.mode === "actions") return held ? C.white : warn ? C.orange : data._cool.has(Math.floor(n / 20)) ? C.blue : "#22344c";
  const m = MODES[view.mode], v = data[m.key] ? data[m.key][n] : null;
  if (v === null || v === undefined) return C.none;
  return rgb(ramp((v - m.lo) / (m.hi - m.lo)));
}

// ---- scene ------------------------------------------------------------------------------
function build(canvas) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#071a2e");
  scene.fog = new THREE.Fog("#071a2e", 22, 40);
  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = false;
  controls.maxPolarAngle = Math.PI * 0.495;
  controls.minDistance = 1.5; controls.maxDistance = 30;
  scene.add(new THREE.HemisphereLight("#cfe4ff", "#0b1a2e", 1.6));
  const sun = new THREE.DirectionalLight("#ffffff", 1.2); sun.position.set(-6, 12, 10); scene.add(sun);

  const floor = new THREE.Mesh(new THREE.PlaneGeometry(16, 11), new THREE.MeshStandardMaterial({ color: "#10223a", roughness: 0.9 }));
  floor.rotation.x = -Math.PI / 2; floor.position.set(5.2, 0, 3.0); scene.add(floor);
  const grid = new THREE.GridHelper(16, 26, "#1d3a5c", "#16304f"); grid.position.set(5.2, 0.002, 3.0); scene.add(grid);

  const shellMat = new THREE.MeshStandardMaterial({ color: "#1b2f4a", transparent: true, opacity: 0.38, roughness: 0.7, depthWrite: false });
  const edgeMat = new THREE.LineBasicMaterial({ color: "#36597f" });
  const shellGeo = new THREE.BoxGeometry(RW, RH, RD), edgeGeo = new THREE.EdgesGeometry(shellGeo);
  const shells = new THREE.Group();
  for (let r = 0; r < 49; r++) {
    const g = new THREE.Group();
    g.add(new THREE.Mesh(shellGeo, shellMat), new THREE.LineSegments(edgeGeo, edgeMat));
    g.position.set(rackX(r), RH / 2, rackZ(r));
    shells.add(g);
  }
  scene.add(shells);

  const nodeGeo = new THREE.BoxGeometry(RW - 0.06, SLOT - 0.012, RD - 0.1);
  const nodes = new THREE.InstancedMesh(nodeGeo, new THREE.MeshStandardMaterial({ roughness: 0.55, metalness: 0.05 }), 980);
  const mtx = new THREE.Matrix4();
  for (let n = 0; n < 980; n++) {
    const r = Math.floor(n / 20);
    nodes.setMatrixAt(n, mtx.makeTranslation(rackX(r), slotY(n % 20), rackZ(r)));
    nodes.setColorAt(n, new THREE.Color(C.none));
  }
  scene.add(nodes);

  // markers rebuilt on each update: holds (white frames), selection (cyan), cooling (blue rack frames)
  const marks = new THREE.Group(); scene.add(marks);
  const markGeo = new THREE.EdgesGeometry(new THREE.BoxGeometry(RW - 0.02, SLOT + 0.004, RD - 0.06));
  const coolGeo = new THREE.EdgesGeometry(new THREE.BoxGeometry(RW + 0.08, RH + 0.08, RD + 0.08));
  // warning strips on the front of each warning node
  const stripGeo = new THREE.BoxGeometry(0.06, SLOT - 0.02, 0.02);
  const strips = new THREE.InstancedMesh(stripGeo, new THREE.MeshBasicMaterial({ color: C.orange }), 980);
  strips.count = 0; scene.add(strips);
  // heat skyline: one bar per rack, height = share of its nodes at or above 75 C
  const sky = new THREE.Group();
  const skyGeo = new THREE.BoxGeometry(RW * 0.7, 1, RD * 0.7); skyGeo.translate(0, 0.5, 0);
  for (let r = 0; r < 49; r++) {
    const bar = new THREE.Mesh(skyGeo, new THREE.MeshBasicMaterial({ color: C.red, transparent: true, opacity: 0.55 }));
    bar.position.set(rackX(r), RH + 0.05, rackZ(r)); bar.scale.y = 0.001; sky.add(bar);
  }
  scene.add(sky);

  const t = { renderer, scene, camera, controls, nodes, shells, marks, markGeo, coolGeo, strips, sky, canvas, labels: [] };
  controls.addEventListener("change", () => draw(t));
  return t;
}

function draw(t) {
  t.renderer.render(t.scene, t.camera);
  placeLabels(t);
}

function resize(t) {
  const w = t.canvas.clientWidth, h = t.canvas.clientHeight;
  if (!w || !h) return;
  t.renderer.setSize(w, h, false);
  t.camera.aspect = w / h; t.camera.updateProjectionMatrix();
  draw(t);
}

function flyTo(t, name, instant = false) {
  const to = CAMERAS[name], p0 = t.camera.position.clone(), q0 = t.controls.target.clone();
  const p1 = new THREE.Vector3(...to.pos), q1 = new THREE.Vector3(...to.target);
  if (instant) { t.camera.position.copy(p1); t.controls.target.copy(q1); t.controls.update(); draw(t); return; }
  const start = performance.now(), dur = 650;
  const step = (now) => {
    const f = Math.min(1, (now - start) / dur), e = f < 0.5 ? 2 * f * f : 1 - (-2 * f + 2) ** 2 / 2;
    t.camera.position.lerpVectors(p0, p1, e); t.controls.target.lerpVectors(q0, q1, e); t.controls.update();
    draw(t);
    if (f < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function paint(t) {
  const col = new THREE.Color();
  for (let n = 0; n < 980; n++) t.nodes.setColorAt(n, col.set(nodeColor(n)));
  t.nodes.instanceColor.needsUpdate = true;

  const mtx = new THREE.Matrix4();
  let k = 0;
  if (data.warn15) {
    for (let n = 0; n < 980; n++) {
      if (data.warn15[n] !== null && data.warn15[n] >= data.warn_threshold) {
        const r = Math.floor(n / 20);
        t.strips.setMatrixAt(k++, mtx.makeTranslation(rackX(r) - RW / 2 + 0.07, slotY(n % 20), rackZ(r) + RD / 2 - 0.03));
      }
    }
  }
  t.strips.count = k; t.strips.instanceMatrix.needsUpdate = true;

  t.marks.clear();
  const frame = (n, color) => {
    const r = Math.floor(n / 20), m = new THREE.LineSegments(t.markGeo, new THREE.LineBasicMaterial({ color }));
    m.position.set(rackX(r), slotY(n % 20), rackZ(r)); t.marks.add(m);
  };
  for (const n of data._held) frame(n, C.white);
  for (const r of data._cool) {
    const m = new THREE.LineSegments(t.coolGeo, new THREE.LineBasicMaterial({ color: C.blue }));
    m.position.set(rackX(r), RH / 2, rackZ(r)); t.marks.add(m);
  }
  if (view.selected !== null) frame(view.selected, C.cyan);

  const temps = data.gpu0_core_temp || [];
  t.sky.visible = view.skyline;
  t.sky.children.forEach((bar, r) => {
    let hot = 0, peak = null;
    for (let s = 0; s < 20; s++) {
      const v = temps[r * 20 + s];
      if (v === null || v === undefined) continue;
      if (v >= 75) hot++;
      peak = peak === null ? v : Math.max(peak, v);
    }
    bar.scale.y = Math.max(0.001, hot / 20 * 1.6);
    bar.material.color.set(peak === null ? C.none : rgb(ramp((peak - 25) / 55)));
  });
  t.shells.visible = !view.xray;
  draw(t);
}

// rack and row labels as HTML over the canvas, so they stay crisp at any zoom
function placeLabels(t) {
  if (!t.labelBox) return;
  const w = t.canvas.clientWidth, h = t.canvas.clientHeight, v = new THREE.Vector3();
  for (const lab of t.labels) {
    v.copy(lab.pos).project(t.camera);
    const vis = v.z < 1 && Math.abs(v.x) < 1.1 && Math.abs(v.y) < 1.1;
    lab.el.style.display = vis ? "block" : "none";
    if (vis) lab.el.style.transform = `translate(${((v.x + 1) / 2 * w).toFixed(0)}px, ${((1 - v.y) / 2 * h).toFixed(0)}px) translate(-50%, -100%)`;
  }
}

function makeLabels(t, box) {
  t.labelBox = box;
  const add = (text, pos, style) => {
    const e = el("div", { style: `position:absolute;left:0;top:0;pointer-events:none;white-space:nowrap;${style}` }, text);
    box.append(e); t.labels.push({ el: e, pos: new THREE.Vector3(...pos) });
  };
  for (const [y, name] of Object.entries(ROW)) add(`Row ${name}`, [-0.9, 0.05, ROW_Z[y] + 0.4], `color:${C.cyan};font-size:14px;font-weight:600`);
  for (let r = 0; r < 49; r += 3) add(`R${r}`, [rackX(r), RH + 0.12, rackZ(r) + RD / 2], "color:#a3b8cf;font-size:10px");
}

// ---- interaction ------------------------------------------------------------------------
function pick(t, ev) {
  const rect = t.canvas.getBoundingClientRect();
  const p = new THREE.Vector2(((ev.clientX - rect.left) / rect.width) * 2 - 1, -((ev.clientY - rect.top) / rect.height) * 2 + 1);
  const ray = new THREE.Raycaster(); ray.setFromCamera(p, t.camera);
  const hit = ray.intersectObject(t.nodes)[0];
  return hit ? hit.instanceId : null;
}

function nodeLine(n) {
  const parts = [`Node ${n} · rack ${Math.floor(n / 20)}`];
  if (data.gpu0_core_temp[n] !== null) parts.push(fmtTemp(data.gpu0_core_temp[n]));
  if (data.warn15 && data.warn15[n] !== null) parts.push(`P ${data.warn15[n].toFixed(2)}`);
  if (data._held.has(n)) parts.push("on hold");
  return parts.join(" · ");
}

// ---- page -------------------------------------------------------------------------------
function seg(items, on, click) {
  return el("div", { style: "display:flex;flex-wrap:wrap;gap:6px" }, items.map(([k, label]) => {
    const b = el("button", { class: k === on ? "btn" : "btn ghost", "aria-pressed": k === on ? "true" : "false", style: "padding:6px 10px;font-size:13px" }, label);
    b.addEventListener("click", () => click(k)); return b;
  }));
}

function legend() {
  if (view.mode === "actions") {
    return el("div", { class: "small", style: "font-size:12px;display:flex;gap:12px;flex-wrap:wrap" },
      [[C.white, "on hold"], [C.orange, "warning"], [C.blue, "rack with cooling requested"], ["#22344c", "no action"]].map(([c, t]) => el("span", { style: "display:flex;gap:6px;align-items:center" }, el("span", { style: `width:10px;height:10px;border-radius:2px;background:${c}` }), t)));
  }
  const m = MODES[view.mode], grad = `linear-gradient(90deg,${[0, 0.2, 0.4, 0.6, 0.8, 1].map((f) => rgb(ramp(f))).join(",")})`;
  return el("div", { class: "small", style: "font-size:12px;display:flex;gap:8px;align-items:center;flex-wrap:wrap" },
    m.fmt(m.lo), el("span", { style: `width:140px;height:10px;border-radius:3px;background:${grad}` }), m.fmt(m.hi),
    el("span", {}, "· white frame: on hold · orange strip: warning · blue frame: cooling requested · grey: no reading"));
}

function timeline() {
  const tl = data.timeline, W = 1000, H = 64, n = tl.peaks.length, peak = Math.max(1, ...tl.peaks.filter((v) => v !== null));
  const s = window.Charts.svg("svg", { viewBox: `0 0 ${W} ${H + 18}`, width: "100%", role: "img", "aria-label": "Nodes at 75 °C or more, peak per bucket", style: "cursor:pointer;touch-action:none" });
  const bw = W / n;
  tl.peaks.forEach((v, k) => {
    if (v === null) { s.append(window.Charts.svg("rect", { x: k * bw, y: H - 3, width: Math.max(1, bw - 1), height: 3, fill: "#3a4a5e" })); return; }
    const h = (H - 6) * v / peak;
    s.append(window.Charts.svg("rect", { x: k * bw, y: H - h, width: Math.max(1, bw - 1), height: h, fill: C.red, opacity: 0.75 }));
  });
  const xOf = (minute) => (minute - tl.start_minute) / (data.now_minute - tl.start_minute + 1) * W;
  if (!data.live) s.append(window.Charts.svg("rect", { x: Math.max(0, xOf(data.minute) - 1.5), y: 0, width: 3, height: H, fill: C.cyan }));
  for (const f of [0, 0.25, 0.5, 0.75]) {
    const minute = tl.start_minute + Math.round(f * (data.now_minute - tl.start_minute));
    s.append(window.Charts.svg("text", { x: f * W + 2, y: H + 14, fill: "#a3b8cf", "font-size": 11 }, fmtTime(new Date(Date.parse(data.now) - (data.now_minute - minute) * 60e3).toISOString(), view.span === "7d" ? { day: "numeric", month: "short" } : undefined)));
  }
  s.append(window.Charts.svg("text", { x: W - 2, y: H + 14, fill: C.cyan, "font-size": 11, "font-weight": 700, "text-anchor": "end" }, "now"));
  const choose = (ev) => {
    const r = s.getBoundingClientRect(), f = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
    const minute = tl.start_minute + Math.round(f * (data.now_minute - tl.start_minute));
    return minute >= data.now_minute ? null : minute;
  };
  let dragging = false;
  s.addEventListener("pointerdown", (ev) => { dragging = true; s.setPointerCapture(ev.pointerId); });
  s.addEventListener("pointerup", (ev) => { if (dragging) { dragging = false; view.at = choose(ev); load(); } });
  return el("div", {}, el("div", { style: "display:flex;justify-content:space-between;font-size:12px;color:#a3b8cf;margin-bottom:2px" },
    el("span", {}, `Nodes ≥75 °C, peak per ${tl.step_min} min · click or drag to look back`), el("span", {}, `peak ${peak}`)), s);
}

function sidePanel() {
  const temps = data.gpu0_core_temp;
  const hottest = temps.map((v, n) => [v, n]).filter(([v]) => v !== null).sort((a, b) => b[0] - a[0]).slice(0, 6);
  const list = el("ul", { style: "list-style:none;margin:0;padding:0" }, hottest.map(([v, n]) => {
    const li = el("li", { style: "display:flex;justify-content:space-between;padding:7px 0;border-bottom:1px solid #1b3553;font-size:13px;cursor:pointer" },
      el("span", {}, el("span", { style: `display:inline-block;width:10px;height:10px;border-radius:2px;background:${rgb(ramp((v - 25) / 55))};margin-right:8px` }), `Node ${n} · rack ${Math.floor(n / 20)}`), el("b", {}, fmtTemp(v)));
    li.addEventListener("click", () => { view.selected = n; render(); });
    return li;
  }));
  const n = view.selected;
  let card = el("p", { class: "small", style: "font-size:13px" }, "Click a node in the hall for its details.");
  if (n !== null) {
    const r = Math.floor(n / 20), held = data.held.find((h) => h.node === n), w = data.warn15 ? data.warn15[n] : null;
    const status = held ? `on hold to ${fmtTime(held.until)}` : data._cool.has(r) ? "rack cooling requested" : data.node_state[n] !== "ok" ? data.node_state[n] : "running";
    const cell = (lab, val, color) => el("div", {}, el("p", { class: "lab" }, lab), el("b", { style: color ? `color:${color}` : null }, val));
    card = el("div", { style: "background:#16304f;border-radius:10px;padding:12px" },
      el("h2", { style: "margin:0;font-size:18px" }, `Node ${n}`),
      el("p", { class: "note", style: "margin:2px 0 8px" }, `Rack ${r} · row ${ROW[RACKS[r][1]]} · slot ${(n % 20) + 1} of 20`),
      el("div", { class: "grid", style: "grid-template-columns:1fr 1fr;gap:8px" },
        cell("GPU0", data.gpu0_core_temp[n] === null ? "no reading" : fmtTemp(data.gpu0_core_temp[n])),
        cell("Warning", w === null ? "–" : w.toFixed(2), w !== null && w >= data.warn_threshold ? C.red : null),
        cell("Power", data.total_power[n] === null ? "–" : `${Math.round(data.total_power[n]).toLocaleString("en-GB")} W`),
        cell("Status", status, held ? C.cyan : null)),
      el("a", { href: `#live?node=${n}`, style: "display:inline-block;margin-top:10px;font-size:13px" }, "Open in Live →"));
  }
  const toggle = (label, key) => {
    const cb = el("input", { type: "checkbox", checked: view[key] ? true : null });
    cb.addEventListener("change", () => { view[key] = cb.checked; paint(three); });
    return el("label", { style: "display:flex;gap:8px;align-items:center;font-size:13px;margin-top:6px" }, cb, label);
  };
  return el("aside", { class: "card", style: "flex:1 1 320px;display:flex;flex-direction:column;gap:14px" },
    el("div", {}, el("p", { class: "lab" }, "Colour servers by"), seg(Object.entries(MODES).map(([k, m]) => [k, m.label]), view.mode, (k) => { view.mode = k; render(); })),
    el("div", {}, el("p", { class: "lab" }, "Camera"), seg(Object.entries(CAMERAS).map(([k, c]) => [k, c.label]), view.camera, (k) => { view.camera = k; flyTo(three, k); render(); }),
      toggle("Heat skyline above racks", "skyline"), toggle("X-ray: hide rack shells", "xray")),
    el("div", {}, el("p", { class: "lab" }, `Hottest nodes${data.live ? "" : ` at ${fmtTime(data.time)}`}`), list),
    card);
}

let hallBox = null, tip = null, headline = null, legendBox = null, timelineBox = null, controlsBox = null, sideBox = null;

function shell() {
  // the canvas and its scene are built once and kept; only the panels around them change
  const canvas = el("canvas", { style: "width:100%;height:100%;display:block;outline:none", tabindex: "0", "aria-label": "3D view of the data hall: drag to orbit, scroll to zoom, click a node" });
  const labels = el("div", { style: "position:absolute;inset:0;pointer-events:none;overflow:hidden" });
  tip = el("div", { role: "status", style: "position:absolute;pointer-events:none;display:none;background:#0a1628ee;border:1px solid #24456a;border-radius:7px;padding:6px 9px;font-size:12px;white-space:nowrap" });
  hallBox = el("div", { style: "position:relative;height:560px" }, canvas, labels, tip);
  headline = el("div", { style: "padding:16px 18px 0" });
  legendBox = el("div", { style: "padding:8px 18px 12px" });
  controlsBox = el("div", { style: "display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin-bottom:6px" });
  timelineBox = el("div");
  sideBox = el("div", { style: "display:contents" });
  const main = el("section", { class: "card", style: "flex:999 1 760px;padding:0;overflow:hidden;background:radial-gradient(120% 90% at 50% 30%,#0e3256,#071a2e 70%)" },
    headline, hallBox, legendBox, el("div", { style: "border-top:1px solid #24456a;padding:12px 18px 16px;background:#0b1a2ecc" }, controlsBox, timelineBox));
  sec.replaceChildren(el("div", { style: "display:flex;flex-wrap:wrap;gap:16px" }, main, sideBox));

  try { three = build(canvas); } catch (e) {
    console.error(e);
    hallBox.replaceChildren(el("div", { class: "placeholder", style: "height:100%" }, "The 3D view needs WebGL, which this browser has turned off. Fleet shows the same hall as a 2-D map."));
    three = null; return;
  }
  makeLabels(three, labels);
  new ResizeObserver(() => resize(three)).observe(hallBox);
  flyTo(three, view.camera, true);
  canvas.addEventListener("pointermove", (ev) => {
    if (!data || ev.buttons) return;
    const n = pick(three, ev);
    if (n === view.hover) { if (n !== null) moveTip(ev); return; }
    view.hover = n;
    canvas.style.cursor = n === null ? "grab" : "pointer";
    if (n === null) { tip.style.display = "none"; return; }
    tip.textContent = nodeLine(n); tip.style.display = "block"; moveTip(ev);
  });
  canvas.addEventListener("pointerleave", () => { tip.style.display = "none"; view.hover = null; });
  let down = null;
  canvas.addEventListener("pointerdown", (ev) => { down = [ev.clientX, ev.clientY]; });
  canvas.addEventListener("pointerup", (ev) => {
    if (!down || Math.hypot(ev.clientX - down[0], ev.clientY - down[1]) > 4) return;   // a drag, not a click
    const n = pick(three, ev);
    view.selected = n; render();
  });
}

function moveTip(ev) {
  const r = hallBox.getBoundingClientRect();
  tip.style.left = `${ev.clientX - r.left + 14}px`; tip.style.top = `${ev.clientY - r.top + 12}px`;
}

function render() {
  if (!data) return;
  if (!hallBox || !sec.contains(hallBox)) shell();
  data._held = new Set(data.held.map((h) => h.node));
  data._cool = new Set(data.cooling_racks);
  const hot = data.gpu0_core_temp.filter((v) => v !== null && v >= 75).length;
  const warn = data.warn15 ? data.warn15.filter((v) => v !== null && v >= data.warn_threshold).length : 0;
  headline.replaceChildren(
    el("h1", { style: "margin:0;font-size:24px;font-weight:600" }, `Marconi100 data hall · ${fmtTime(data.time)}`),
    el("p", { style: "margin:4px 0 0;color:#a3b8cf;font-size:13px" },
      data.feed === "down" ? "Monitoring feed down at this minute: readings missing." :
        `${hot} nodes ≥75 °C · ${warn} warnings · ${data.held.length} on hold · cooling requested: ${data.cooling_racks.length ? data.cooling_racks.map((r) => `rack ${r}`).join(", ") : "none"}`));
  legendBox.replaceChildren(legend(), el("div", { class: "small", style: "font-size:12px;margin-top:4px" }, "Drag to orbit · right-drag to pan · scroll to zoom · click a node"));
  const pill = data.live
    ? el("span", { style: `display:flex;align-items:center;gap:6px;background:#0f3d3a;color:${C.cyan};border-radius:999px;padding:4px 10px;font-size:12px;font-weight:700` }, el("span", { style: `width:8px;height:8px;border-radius:50%;background:${C.cyan}` }), `LIVE · ${fmtTime(data.now)}`)
    : el("span", { style: `display:flex;align-items:center;gap:6px;background:#3d2a0f;color:${C.orange};border-radius:999px;padding:4px 10px;font-size:12px;font-weight:700` }, `LOOKING BACK · ${fmtTime(data.time, { day: "numeric", month: "short" })}`);
  const stepBtn = (label, delta) => {
    const b = el("button", { class: "btn ghost", style: "padding:6px 10px;font-size:13px", disabled: (delta > 0 && data.live) ? true : null }, label);
    b.addEventListener("click", () => { const m = data.minute + delta; view.at = m >= data.now_minute ? null : m; load(); });
    return b;
  };
  const liveBtn = el("button", { class: data.live ? "btn ghost" : "btn", style: "padding:6px 10px;font-size:13px", disabled: data.live ? true : null }, "Return to live");
  liveBtn.addEventListener("click", () => { view.at = null; load(); });
  controlsBox.replaceChildren(pill, el("span", { style: "font-size:13px;color:#a3b8cf" }, "Look back"),
    seg(SPANS.map((s) => [s, s]), view.span, (s) => { view.span = s; load(); }), el("span", { style: "flex:1" }),
    stepBtn("◀ 10 min", -10), stepBtn("10 min ▶", 10), liveBtn);
  timelineBox.replaceChildren(timeline());
  sideBox.replaceChildren(sidePanel());
  if (three) { paint(three); resize(three); }
}

async function load() {
  if (busy) return;
  busy = true;
  try {
    const q = new URLSearchParams({ span: view.span });
    if (view.at !== null) q.set("at", view.at);
    data = await api(`/api/hall?${q}`);
    render();
  } catch (e) {
    console.error(e);
    sec.replaceChildren(el("div", { class: "placeholder" }, "Could not load the data hall."));
    hallBox = null;
  } finally { busy = false; }
}

// live: follow the clock on each poll; looking back: stay on the chosen minute
window.Cassandra.tab("hall", { refresh: load, render });
