/* STRATA Digital Twin and Analytics dashboard.
 *
 * Measured values only. A missing or invalid reading is drawn as a gap and
 * labelled unavailable; it is never replaced by zero or by the last known value
 * presented as current. Displacement is magnified for legibility and the
 * magnification is stated on screen next to a scale bar.
 */
"use strict";

const DISPLACEMENT_ORDER = ["BASE", "FLOOR_1", "FLOOR_2", "FLOOR_3", "stage_relative_x"];
// Acceleration channels, bottom of the structure to the top. Each one takes
// the colour of its layer, so a colour means the same layer in both charts.
const ACCEL_ORDER = ["base_accel_x", "stage_accel_x", "floor1_accel_x",
  "floor2_accel_x", "roof_accel_x"];
const CHANNEL_VAR = {
  BASE: "--c-base", FLOOR_1: "--c-f1", FLOOR_2: "--c-f2",
  FLOOR_3: "--c-f3", stage_relative_x: "--c-stage",
  base_accel_x: "--c-base", stage_accel_x: "--c-f1", floor1_accel_x: "--c-f1",
  floor2_accel_x: "--c-f2", roof_accel_x: "--c-f3",
};
const FUSED_PREFIX = "fused_", IMU_ONLY_PREFIX = "imu_int_";
const PRETTY = {
  BASE: "base", FLOOR_1: "stage / floor 1", FLOOR_2: "floor 2", FLOOR_3: "roof",
  stage_relative_x: "stage vs base", base_accel_x: "base accel",
  stage_accel_x: "stage / floor 1 accel",
  floor1_accel_x: "floor 1 accel", floor2_accel_x: "floor 2 accel", roof_accel_x: "roof accel",
};
const FAULT_IDS = ["fault_marker_loss", "fault_reference_loss", "fault_imu_dropout",
  "fault_imu_saturation", "fault_duplicates", "fault_unmapped_imu_clock",
  "fault_sensor_errors"];
// The acceleration chart's legend already says "acceleration" in its title, so
// there the layer name alone is enough and the rows stay short.
const SHORT_ACCEL = { base_accel_x: "base", stage_accel_x: "stage / floor 1", floor1_accel_x: "floor 1",
  floor2_accel_x: "floor 2", roof_accel_x: "roof" };
const unitText = (unit) => (unit === "m/s2" ? "m/s²" : unit || "");
// Reasons the sources report, in words an observer understands.
const REASON_TEXT = { reference_lost: "no camera reference", missing: "marker lost",
  occluded: "marker hidden", saturated: "sensor saturated", unspecified: "no data" };
const reasonText = (reason) => REASON_TEXT[reason] || (reason || "no data").replace(/_/g, " ");
const MAX_POINTS = 3000;
const GAP_MS = 250;   // longer than this between samples is a gap, never a line
const STORE_KEY = "strata-m4-ui";
const EXPECTED_SERVER = "0.5.0";

/* A control the user has just changed belongs to the user until the server has
 * answered. Without this, the 30 Hz status stream would put back the old server
 * value while the request is still in flight - or forever, if it failed - and
 * the user's click would silently lose. */
const pending = new Map();      // control id -> value the user chose
const hold = (ids) => ids.forEach((id) => pending.set(id, readControl(id)));
const release = (ids) => ids.forEach((id) => pending.delete(id));
function readControl(id) {
  const control = el(id);
  return control.type === "checkbox" ? control.checked : control.value;
}
function syncControl(id, value) {
  if (pending.has(id)) return;              // the user's choice is in flight
  const control = el(id);
  if (!control || document.activeElement === control) return;
  if (control.type === "checkbox") control.checked = Boolean(value);
  else if (String(control.value) !== String(value)) control.value = value;
}

const series = new Map();
let status = null;
let windowSpanMs = 20000;
let configuredPxPerMm = 6;
let palette = {};

const el = (id) => document.getElementById(id);
const fmt = (v, d = 2) =>
  v === null || v === undefined || Number.isNaN(v) ? "—" : Number(v).toFixed(d);
const signed = (v, d = 1) => (v >= 0 ? "+" : "") + Number(v).toFixed(d);

/* ------------------------------------------------------------ preferences */
function readPrefs() {
  try { return JSON.parse(localStorage.getItem(STORE_KEY) || "{}"); }
  catch (error) { return {}; }
}
function writePrefs(patch) {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify({ ...readPrefs(), ...patch }));
  } catch (error) { /* a private window must not break the dashboard */ }
}

function readPalette() {
  const style = getComputedStyle(document.documentElement);
  const get = (name) => style.getPropertyValue(name).trim();
  palette = {
    grid: get("--grid"), axis: get("--axis"), muted: get("--muted"),
    ink: get("--ink"), line: get("--line"), warn: get("--warn"),
    off: get("--c-off"), on: get("--c-on"), accel: get("--c-accel"),
    channel: Object.fromEntries(
      Object.entries(CHANNEL_VAR).map(([key, name]) => [key, get(name)])),
  };
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  el("themeToggle").textContent = theme === "dark" ? "☀" : "☾";
  el("themeToggle").title = theme === "dark" ? "Açık temaya geç" : "Koyu temaya geç";
  readPalette();
  if (el("abLegend").innerHTML) renderAbLegends();
  redrawCharts();
}

function initTheme() {
  const saved = readPrefs().theme;
  const preferred = window.matchMedia
    && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  applyTheme(saved || preferred);
}

/* The twin is as tall as the column of charts beside it, so the panel has one
 * bottom edge. Height alone is set; the drawing keeps its proportions. */
let fitting = false;
let twinStretch = 1;            // drawing height / its natural height
function fitTwin() {
  if (fitting) return;
  fitting = true;
  const svg = el("structure");
  const charts = document.querySelector(".stage > .charts");
  svg.style.height = "";
  svg.style.width = "";
  twinStretch = 1;
  svg.setAttribute("viewBox", "0 0 420 330");
  const s = svg.getBoundingClientRect(), c = charts.getBoundingClientRect();
  const besideIt = c.top < s.bottom && c.left > s.left;
  if (!svg.classList.contains("orbit") && besideIt && s.width > 0) {
    const target = Math.round(c.bottom - s.top);
    if (target > s.height && target < 1000) {
      svg.style.width = `${Math.round(s.width)}px`;     // width stays as it was
      svg.style.height = `${target}px`;
      twinStretch = (target * 420) / (s.width * 330);
    }
  }
  fitting = false;
  requestAnimationFrame(redrawCharts);
}

function setFocus(on) {
  document.body.classList.toggle("focus", on);
  el("focusToggle").classList.toggle("on", on);
  el("focusToggle").title = on ? "Sunum modundan çık" : "Sunum modu";
  writePrefs({ focus: on });
  requestAnimationFrame(fitTwin);
}

/* ---------------------------------------------------------------- series */
function ingest(points) {
  for (const point of points) {
    const key = `${point.source}/${point.channel}`;
    let entry = series.get(key);
    if (!entry) {
      entry = { channel: point.channel, source: point.source,
                quantity: point.quantity, unit: point.unit, points: [] };
      series.set(key, entry);
    }
    const last = entry.points[entry.points.length - 1];
    if (last && point.t_ms < last.t - 2000) entry.points.length = 0;   // a new run began
    entry.points.push({ t: point.t_ms, v: point.valid ? point.value : null });
    if (entry.points.length > MAX_POINTS) {
      entry.points.splice(0, entry.points.length - MAX_POINTS);
    }
  }
}

const displacementSeries = () => DISPLACEMENT_ORDER
  .map((channel) => [...series.values()].find((e) => e.channel === channel))
  .filter(Boolean);
const accelerationSeries = () => {
  const rank = (channel) => { const i = ACCEL_ORDER.indexOf(channel); return i < 0 ? 99 : i; };
  return [...series.values()].filter((e) => e.quantity === "acceleration")
    .sort((a, b) => rank(a.channel) - rank(b.channel));
};

function redrawCharts() {
  drawChart(el("dispChart"), shown(displacementSeries()), "mm");
  drawChart(el("accelChart"), shown(accelerationSeries()), "m/s²");
  drawAbStatic();
  drawRecSection();
  drawFusion();
}

/* ---------------------------------------------------------------- charts */
// "-0" on an axis reads like a sign error; anything that rounds to zero is 0.
function axisNumber(value, digits) {
  const text = value.toFixed(digits);
  return Number(text) === 0 ? (0).toFixed(digits) : text;
}

function drawChart(canvas, entries, unit) {
  const ctx = canvas.getContext("2d");
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 600;
  const height = canvas.clientHeight || canvas.height;
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);

  const pad = { l: 46, r: 12, t: 10, b: 20 };
  const plotW = width - pad.l - pad.r;
  const plotH = height - pad.t - pad.b;

  let tMax = -Infinity;
  for (const entry of entries) {
    for (const point of entry.points) {
      if (point.t !== null && point.t !== undefined && point.t > tMax) tMax = point.t;
    }
  }
  ctx.font = "11px system-ui, sans-serif";
  if (!Number.isFinite(tMax)) {
    ctx.fillStyle = palette.muted;
    ctx.fillText("waiting for samples…", pad.l, height / 2);
    return;
  }

  const tMin = tMax - windowSpanMs;
  let vMin = Infinity, vMax = -Infinity, any = false;
  for (const entry of entries) {
    for (const point of entry.points) {
      if (point.t < tMin || point.v === null) continue;
      any = true;
      if (point.v < vMin) vMin = point.v;
      if (point.v > vMax) vMax = point.v;
    }
  }
  if (!any) { vMin = -1; vMax = 1; }
  if (vMin === vMax) { vMin -= 1; vMax += 1; }
  const margin = (vMax - vMin) * 0.12;
  vMin -= margin; vMax += margin;

  const xOf = (t) => pad.l + ((t - tMin) / (tMax - tMin || 1)) * plotW;
  const yOf = (v) => pad.t + plotH - ((v - vMin) / (vMax - vMin)) * plotH;

  const span = vMax - vMin;
  const digits = span >= 20 ? 0 : span >= 2 ? 1 : span >= 0.2 ? 2 : 3;
  ctx.strokeStyle = palette.grid;
  ctx.lineWidth = 1;
  ctx.fillStyle = palette.muted;
  for (let i = 0; i <= 4; i += 1) {
    const value = vMin + (span * i) / 4;
    const y = Math.round(yOf(value)) + 0.5;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(width - pad.r, y); ctx.stroke();
    ctx.fillText(axisNumber(value, digits), 4, y + 3);
  }
  if (vMin < 0 && vMax > 0) {
    ctx.strokeStyle = palette.axis;
    const y = Math.round(yOf(0)) + 0.5;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(width - pad.r, y); ctx.stroke();
  }
  ctx.fillStyle = palette.muted;
  ctx.fillText(`${((tMax - tMin) / 1000).toFixed(0)} s · ${unit}`, pad.l, height - 6);
  const stamp = `t = ${(tMax / 1000).toFixed(1)} s`;
  ctx.fillText(stamp, width - pad.r - ctx.measureText(stamp).width, height - 6);

  // Shade every stretch where a channel has no valid value - an invalid
  // sample or no sample at all. A gap must be visible even when another
  // channel's line happens to run through the same place.
  const missing = [];
  for (const entry of entries) {
    let start = null, prev = null;
    for (const point of entry.points) {
      if (point.t < tMin) { prev = point; continue; }
      const silent = prev !== null && point.t - prev.t > GAP_MS;
      if (silent && start === null) missing.push([entry, prev.t, point.t]);
      if (point.v === null) { if (start === null) start = point.t; }
      else if (start !== null) { missing.push([entry, start, point.t]); start = null; }
      prev = point;
    }
    if (start !== null) missing.push([entry, start, tMax]);
    if (prev && prev.v !== null && tMax - prev.t > GAP_MS) missing.push([entry, prev.t, tMax]);
  }
  for (const [entry, a, b] of missing) {
    ctx.fillStyle = entry.color || palette.channel[entry.channel] || palette.warn;
    ctx.globalAlpha = 0.13;
    const x0 = xOf(Math.max(a, tMin)), x1 = xOf(b);
    ctx.fillRect(x0, pad.t, Math.max(2, x1 - x0), plotH);
    ctx.globalAlpha = 1;
  }
  // Say what a shaded band means while one is on screen.
  // It goes between the two footer labels, in the longest wording that fits.
  if (missing.length) {
    const left = pad.l + ctx.measureText(`${((tMax - tMin) / 1000).toFixed(0)} s · ${unit}`).width + 14;
    const right = width - pad.r - ctx.measureText(stamp).width - 14;
    const note = ["shaded band = no data from the channel of that colour",
      "shaded = no data", ""].find((text) => ctx.measureText(text).width <= right - left);
    if (note) {
      ctx.fillStyle = palette.warn;
      ctx.fillText(note, left + (right - left - ctx.measureText(note).width) / 2, height - 6);
    }
  }

  for (const entry of entries) {
    ctx.strokeStyle = entry.color || palette.channel[entry.channel] || palette.muted;
    ctx.lineWidth = entry.width || { stage_relative_x: 1.3, FLOOR_3: 2.4, BASE: 2.0 }[entry.channel] || 1.7;
    ctx.setLineDash(entry.dash || (entry.channel === "stage_relative_x" ? [5, 4] : []));
    ctx.lineJoin = "round";
    ctx.beginPath();
    let open = false, lastT = null;
    for (const point of entry.points) {
      if (point.t < tMin) continue;
      if (point.v === null) { open = false; continue; }   // a gap stays a gap
      if (lastT !== null && point.t - lastT > GAP_MS) open = false;  // so does silence
      const x = xOf(point.t), y = yOf(point.v);
      if (open) ctx.lineTo(x, y); else { ctx.moveTo(x, y); open = true; }
      lastT = point.t;
    }
    ctx.stroke();
    ctx.setLineDash([]);
  }
}

/* Channels the operator chose to hide from the charts. Remembered between
 * visits; the data itself keeps flowing and is still recorded. */
const hiddenChannels = new Set(readPrefs().hiddenChannels || []);
const shown = (entries) => entries.filter((entry) => !hiddenChannels.has(entry.channel));

/* Built once per set of channels, then only the numbers change, so a click on
 * a checkbox is never lost to a re-render. */
function renderLegend(node, entries) {
  const keys = entries.map((entry) => entry.channel).join(",");
  if (node.dataset.keys !== keys) {
    node.dataset.keys = keys;
    node.innerHTML = entries.map((entry) => {
      const name = SHORT_ACCEL[entry.channel] || PRETTY[entry.channel] || entry.channel;
      return `<label data-ch="${entry.channel}" title="show or hide ${name} in the chart">
        <input type="checkbox" class="lgToggle"><i></i><span class="nm">${name}</span>
        <b></b><span class="unit">${unitText(entry.unit)}</span></label>`;
    }).join("");
  }
  for (const entry of entries) {
    const item = node.querySelector(`label[data-ch="${entry.channel}"]`);
    if (!item) continue;
    const off = hiddenChannels.has(entry.channel);
    item.classList.toggle("off", off);
    item.querySelector("input").checked = !off;
    item.querySelector("i").style.background = palette.channel[entry.channel] || palette.muted;
    const last = entry.points.length ? entry.points[entry.points.length - 1] : null;
    const value = item.querySelector("b");
    const known = last && last.v !== null;
    value.textContent = known ? signed(last.v, 2) : "no data";
    value.classList.toggle("na", !known);
    item.querySelector(".unit").style.visibility = known ? "" : "hidden";
  }
}

function wireLegendToggles() {
  for (const id of ["dispLegend", "accelLegend", "abTrendLegend", "fusionLegend"]) {
    el(id).addEventListener("change", (event) => {
      const item = event.target.closest("label[data-ch]");
      if (!item) return;
      if (event.target.checked) hiddenChannels.delete(item.dataset.ch);
      else hiddenChannels.add(item.dataset.ch);
      writePrefs({ hiddenChannels: [...hiddenChannels] });
      item.classList.toggle("off", !event.target.checked);
      redrawCharts();
    });
  }
}
/* ------------------------------------------------------------- structure */
const SVG_NS = "http://www.w3.org/2000/svg";
const node = (name, attrs, text) => {
  const element = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attrs || {})) element.setAttribute(key, value);
  if (text !== undefined) element.textContent = text;
  return element;
};

const orbitDefault = { yaw: Math.PI / 5, pitch: 0.30, zoom: 1 };
const orbitCamera = { ...orbitDefault };
let orbitState;

/* Outline of a box on screen (its projected corners' convex hull), and
 * whether two outlines overlap by more than a hair (separating-axis test). */
function convexHull(points) {
  const pts = points.map(([x, y]) => [x, y]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower = [], upper = [];
  for (const p of pts) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  for (let i = pts.length - 1; i >= 0; i -= 1) {
    const p = pts[i];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
    upper.push(p);
  }
  return lower.slice(0, -1).concat(upper.slice(0, -1));
}

function hullsOverlap(a, b) {
  for (const poly of [a, b]) {
    for (let i = 0; i < poly.length; i += 1) {
      const p = poly[i], q = poly[(i + 1) % poly.length];
      const nx = q[1] - p[1], ny = p[0] - q[0];
      const len = Math.hypot(nx, ny) || 1;
      let aMin = Infinity, aMax = -Infinity, bMin = Infinity, bMax = -Infinity;
      for (const [x, y] of a) { const d = (x * nx + y * ny) / len; aMin = Math.min(aMin, d); aMax = Math.max(aMax, d); }
      for (const [x, y] of b) { const d = (x * nx + y * ny) / len; bMin = Math.min(bMin, d); bMax = Math.max(bMax, d); }
      if (aMax <= bMin + 0.05 || bMax <= aMin + 0.05) return false;
    }
  }
  return true;
}

function renderOrbit(svg, { parts, markers }, camera = orbitCamera) {
  const { yaw, pitch, zoom } = camera;
  const cosine = Math.cos(yaw), sine = Math.sin(yaw);
  const tilt = Math.cos(pitch), rise = Math.sin(pitch);
  const project = ([x, y, z]) => {
    const depth = x * sine + z * cosine;
    return [210 + zoom * (x * cosine - z * sine),
      143 - zoom * (y * tilt - depth * rise), y * rise + depth * tilt];
  };
  const gridLine = (a, b, opacity) => {
    const [x1, y1] = project(a), [x2, y2] = project(b);
    svg.appendChild(node("line", { x1, y1, x2, y2, stroke: palette.axis, "stroke-opacity": opacity }));
  };
  for (let tick = -120; tick <= 120; tick += 24) {
    gridLine([tick, -143, -96], [tick, -143, 96], tick === 0 ? 0.36 : 0.16);
  }
  for (let tick = -96; tick <= 96; tick += 24) {
    gridLine([-120, -143, tick], [120, -143, tick], tick === 0 ? 0.36 : 0.16);
  }
  const shade = (hex, factor) => {
    if (!/^#[0-9a-f]{6}$/i.test(hex)) return hex;
    const rgb = hex.slice(1).match(/../g).map(v => Math.min(255, Math.round(parseInt(v, 16) * factor)));
    return `rgb(${rgb.join(",")})`;
  };
  // Painter's algorithm per box, not per face. Sorting single faces by their
  // average depth lets a large face (the table top) be drawn over a small box
  // standing on it at some angles, so parts flickered in and out while the
  // view turned. Boxes are ordered instead: two boxes that overlap on screen
  // are ordered by a plane that separates them, which is exact for boxes that
  // do not intersect; the camera-facing faces of a box never hide each other.
  const view = [sine * tilt, rise, cosine * tilt];      // points at the viewer
  const nearness = ([x, y, z]) => x * view[0] + y * view[1] + z * view[2];
  const boxes = [];
  for (const { x, y, z = 0, width, depth, height, color, known, shear = 0, edge, edgeWidth, hole } of parts) {
    const corners = [
      [-1, -1, -1], [1, -1, -1], [1, -1, 1], [-1, -1, 1],
      [-1, 1, -1], [1, 1, -1], [1, 1, 1], [-1, 1, 1],
    ].map(([a, b, c]) => project([x + a * width / 2 + b * shear / 2, y + b * height / 2, z + c * depth / 2]));
    const faces = [];
    const SEG = 20;
    const holeRing = (side) => Array.from({ length: SEG }, (_, k) => {
      const t = (k / SEG) * 2 * Math.PI;
      return project([x - hole * Math.cos(t), y + side * height / 2, z + hole * Math.sin(t)]);
    });
    // The hole's inner wall: only the part facing the camera (the far side
    // of the bore), seen through the opening. Drawn before the box's faces.
    if (hole && known) {
      const top = holeRing(1), bottom = holeRing(-1);
      for (let k = 0; k < SEG; k += 1) {
        const t = ((k + 0.5) / SEG) * 2 * Math.PI;
        if (tilt * (Math.cos(t) * sine - Math.sin(t) * cosine) <= 0) continue;
        const n = (k + 1) % SEG;
        faces.push({ points: [top[k], top[n], bottom[n], bottom[k]], order: -Infinity,
          color: shade(color, 0.55), edge: shade(color, 0.55), edgeWidth: 0.2, known: true });
      }
    }
    const sides = [[0, 1, 2, 3], [4, 7, 6, 5], [0, 4, 5, 1],
      [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0]];
    sides.forEach((indices, index) => {
      const points = indices.map(i => corners[i]);
      const [a, b, c] = points;
      const winding = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
      if (known && winding >= 0) return;
      const light = [0.62, 1.16, 0.76, 0.88, 0.95, 0.71][index];
      // A through hole: the top and bottom faces get a circular cut-out
      // (drawn even-odd), so what lies behind shows through.
      const cut = hole && known && index < 2 ? holeRing(index === 1 ? 1 : -1) : null;
      faces.push({ points, cut, order: points.reduce((sum, point) => sum + point[2], 0) / 4,
        color: known ? shade(color, light) : color,
        edge: known ? (edge || shade(color, light * 0.72)) : color,
        edgeWidth: known ? (edgeWidth || 0.55) : 0.9, known });
    });
    const xs = corners.map((p) => p[0]), ys = corners.map((p) => p[1]);
    const halfX = width / 2 + Math.abs(shear) / 2;
    boxes.push({
      faces: faces.sort((a, b) => a.order - b.order),
      lo: [x - halfX, y - height / 2, z - depth / 2],
      hi: [x + halfX, y + height / 2, z + depth / 2],
      near: nearness([x, y, z]),
      screen: [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)],
      hull: convexHull(corners),
    });
  }

  // Is box a drawn before box b? Only asked for boxes that overlap on screen.
  const EPS = 0.02;
  const behind = (a, b) => {
    let best = -1, bestOverlap = Infinity;
    for (let k = 0; k < 3; k += 1) {
      if (Math.abs(view[k]) < 1e-6) continue;
      const overlap = Math.min(a.hi[k], b.hi[k]) - Math.max(a.lo[k], b.lo[k]);
      if (overlap <= EPS) {                          // a separating plane
        const aBelow = a.hi[k] <= b.lo[k] + EPS;     // a on the - side of b
        return aBelow === (view[k] > 0);
      }
      if (overlap < bestOverlap) { bestOverlap = overlap; best = k; }
    }
    if (best < 0) return a.near < b.near;
    // Intersecting boxes: treat the axis of least overlap as the separating one.
    const centreA = (a.lo[best] + a.hi[best]) / 2, centreB = (b.lo[best] + b.hi[best]) / 2;
    return (centreA < centreB) === (view[best] > 0);
  };
  const n = boxes.length;
  const after = Array.from({ length: n }, () => []);
  const indegree = new Array(n).fill(0);
  for (let i = 0; i < n; i += 1) {
    const A = boxes[i].screen;
    for (let j = i + 1; j < n; j += 1) {
      const B = boxes[j].screen;
      if (A[2] <= B[0] || B[2] <= A[0] || A[3] <= B[1] || B[3] <= A[1]) continue;
      if (!hullsOverlap(boxes[i].hull, boxes[j].hull)) continue;
      if (behind(boxes[i], boxes[j])) { after[i].push(j); indegree[j] += 1; }
      else { after[j].push(i); indegree[i] += 1; }
    }
  }
  // Kahn's algorithm, farthest ready box first; a cycle (only possible with
  // intersecting boxes) is broken at its farthest box.
  const done = new Array(n).fill(false);
  const ordered = [];
  for (let step = 0; step < n; step += 1) {
    let pick = -1;
    for (let i = 0; i < n; i += 1) {
      if (done[i] || indegree[i] > 0) continue;
      if (pick < 0 || boxes[i].near < boxes[pick].near) pick = i;
    }
    if (pick < 0) {
      for (let i = 0; i < n; i += 1) {
        if (!done[i] && (pick < 0 || boxes[i].near < boxes[pick].near)) pick = i;
      }
    }
    done[pick] = true;
    ordered.push(boxes[pick]);
    for (const j of after[pick]) indegree[j] -= 1;
  }

  const ringPath = (pts) => "M" + pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L") + "Z";
  for (const box of ordered) {
    for (const face of box.faces) {
      if (face.cut) {
        svg.appendChild(node("path", {
          d: ringPath(face.points) + ringPath(face.cut), "fill-rule": "evenodd",
          fill: face.color, stroke: face.edge, "stroke-width": face.edgeWidth,
        }));
        continue;
      }
      svg.appendChild(node("polygon", {
        points: face.points.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" "),
        fill: face.color, "fill-opacity": face.known ? 1 : 0.06, stroke: face.edge,
        "stroke-width": face.edgeWidth, "stroke-dasharray": face.known ? "" : "4 4",
      }));
    }
  }
  if (cosine > 0.45 && Math.abs(pitch) < 0.85) {
    for (const marker of markers) {
      const [x, y] = project([marker.x, marker.y, marker.z]);
      svg.appendChild(node("text", { x, y: y + 1.6, fill: "#e9f1ed",
        "font-size": 4.7, "font-weight": "bold", "text-anchor": "middle" }, marker.id));
    }
  }
}

// Schematic dimensions, not measured actuator stroke or safety limits.
const orbitRig = {
  baseWidth: 150, baseStop: 95, baseStopWidth: 7,
  stageWidth: 121, stageStop: 73, stageStopWidth: 6,
  unitsPerMm: 1.25, maxFloorDrift: 11,
};

function orbitPositions(baseMm, floorMm) {
  const rig = orbitRig;
  let limited = false;
  const constrain = (mm, reference, travel) => {
    if (!Number.isFinite(mm)) return null;
    const projected = mm * rig.unitsPerMm;
    const relative = projected - reference;
    limited ||= Math.abs(relative) > travel;
    return reference + Math.max(-travel, Math.min(travel, relative));
  };
  const baseTravel = rig.baseStop - (rig.baseWidth + rig.baseStopWidth) / 2;
  const stageTravel = rig.stageStop - (rig.stageWidth + rig.stageStopWidth) / 2;
  const base = constrain(baseMm, 0, baseTravel);
  let reference = base ?? 0;
  const floors = floorMm.map((mm, index) => {
    const x = constrain(mm, reference, index === 0 ? stageTravel : rig.maxFloorDrift);
    if (x !== null) reference = x;
    return x;
  });
  return { base, floors, limited };
}

function buildTwinModel(positions, waiting) {
  const parts = [];
  const steel = "#a3adb4";
  const darkSteel = "#44525c";
  const gap = waiting ? palette.muted : palette.warn;
  const add = (x, y, z, width, height, depth, color, known = true, shear = 0, style = {}) =>
    parts.push({ x, y, z, width, height, depth, color: known ? color : gap, known, shear, ...style });
  const wood = "#b8895a";                   // table top
  const plate = "#f6f6f3";                  // floor plates: white, grey edge, centre hole
  const plateEdge = { edge: "#8a9096", edgeWidth: 0.9, hole: 5 };
  const column = "#1d1d1f";
  const carriage = "#c8302c";               // rail carriages under the base and the stage

  // Fixed bench and end stops for the manually moved lower carriage.
  add(0, -106, 0, 226, 11, 144, wood);
  for (const x of [-orbitRig.baseStop, orbitRig.baseStop]) {
    for (const z of [-58, 58]) add(x, -127, z, 9, 31, 9, darkSteel);
    add(x, -91.5, 0, orbitRig.baseStopWidth, 18, 105, "#a86b43");
  }
  for (const z of [-38, 38]) add(0, -97.5, z, 183, 6, 6, steel);       // on the table

  const baseKnown = positions.base !== null;
  const base = positions.base ?? 0;
  add(base, -81, 0, orbitRig.baseWidth, 9, 104, wood, baseKnown);
  for (const z of [-38, 38]) {
    for (const x of [-46, 46]) add(base + x, -90, z, 17, 9, 13, carriage, baseKnown);   // rail to base
  }
  for (const z of [-31, 31]) {
    add(base, -74, z, 140, 5, 5, steel, baseKnown);                // on the base
    for (const x of [-orbitRig.stageStop, orbitRig.stageStop]) {
      add(base + x, -68.5, z, orbitRig.stageStopWidth, 16, 10, "#a86b43", baseKnown);
    }
  }
  // Actuator housing and linkage show the relation between the two stages.
  add(base - 58, -70.5, -44, 23, 12, 16, "#3d5964", baseKnown);
  const stage = positions.floors[0];
  if (baseKnown && stage !== null) {
    const left = base - 46, right = stage;
    add((left + right) / 2, -68, -44, Math.max(3, Math.abs(right - left)), 4, 4, steel);
  } else {
    add(base - 24, -68, -44, 45, 4, 4, steel, false);
  }
  add(stage ?? 0, -60, 0, orbitRig.stageWidth, 8, 88, wood, stage !== null);
  for (const z of [-31, 31]) {
    for (const x of [-34, 34]) add((stage ?? 0) + x, -67.75, z, 13, 7.5, 10, carriage, stage !== null);   // rail to stage
  }

  // Floor 1 is bolted to the upper stage. Flexible uprights connect
  // adjacent measured floors and lean as their X displacement diverges.
  // Square floor plates (77 x 77) with corner columns; the columns are
  // 62.5 tall, the storey 69.5. Illustrative until the rig is measured.
  const FLOOR = 77, COLUMN = 62.5, PLATE = 7, CORNER = 31;
  const elevations = [-52.5, -52.5 + COLUMN + PLATE, -52.5 + 2 * (COLUMN + PLATE)];   // floor 1 rests on the stage
  positions.floors.forEach((x, i) => {
    const y = elevations[i];
    add(x ?? 0, y, 0, FLOOR, PLATE, FLOOR, plate, x !== null, 0, plateEdge);
    if (i === 0) return;
    const below = positions.floors[i - 1];
    const known = x !== null && below !== null;
    const lowerX = below ?? 0, upperX = x ?? 0;
    for (const offset of [-CORNER, CORNER]) {
      for (const z of [-CORNER, CORNER]) {
        add((lowerX + upperX) / 2 + offset, (elevations[i - 1] + y) / 2,
          z, 4, y - elevations[i - 1] - PLATE, 4, column, known, upperX - lowerX);
      }
    }
  });

  // The camera faces the +Z side. Marker mounts are illustrated; the model
  // uses M3's target identities, without asserting physical mount dimensions.
  const markers = [];
  // M3's ArUco markers (DICT_4X4_50): a white quiet zone, a black border
  // one cell wide and the 4 x 4 code of that ID (1 = black cell).
  const marker = (id, x, y, z) => {
    add(x ?? 0, y, z, 14, 14, 2, "#f4f4f1", x !== null);
    if (x === null) return;
    const cell = 1.8;
    add(x, y, z + 1.6, 6 * cell, 6 * cell, 0.6, "#111214");
    ARUCO_4X4[id].forEach((row, r) => [...row].forEach((bit, c) => {
      if (bit === "0") {
        add(x + (c - 1.5) * cell, y + (1.5 - r) * cell, z + 2.4, cell, cell, 0.4, "#f4f4f1");
      }
    }));
  };
  marker(0, -99, -98, 74);
  marker(1, 99, -98, 74);
  marker(10, positions.base, -81, 54);
  // Bottom edge level with the plate's underside, so floor 1's marker clears the stage.
  positions.floors.forEach((x, i) => marker(21 + i, x, elevations[i] + 3.5, 40));

  // M2's planned sensor locations: lower base, common stage/floor 1,
  // floor 2 and roof. The boxes do not imply those sensors are online.
  add(base + 43, -74.5, -16, 18, 4, 12, "#427d67", baseKnown);   // between the rails
  positions.floors.forEach((x, i) =>
    add((x ?? 0) + 29, elevations[i] + 5.5, -21, 15, 4, 11, "#427d67", x !== null));
  return { parts, markers };
}

// Bit patterns of the ArUco DICT_4X4_50 markers M3 uses, generated with OpenCV.
const ARUCO_4X4 = {
  0: ["0100", "1010", "1100", "1101"], 1: ["1111", "0000", "0110", "0101"],
  10: ["0000", "0110", "0110", "1110"], 21: ["0100", "1111", "1101", "0100"],
  22: ["0011", "0011", "0010", "1010"], 23: ["0010", "0010", "0111", "1101"],
};

const clampZoom = (zoom) => Math.max(0.5, Math.min(3, zoom));

/* Rotate and zoom a 3D view: drag to rotate (the model follows the pointer),
 * mouse wheel, two-finger scroll or pinch to zoom (Chrome and Firefox send
 * pinch as a wheel event with ctrlKey, Safari as gesture events), arrow keys
 * and + / - from the keyboard, double-click to reset. Every SVG in `svgs`
 * drives the same camera object, so views sharing a camera turn together. */
function orbitControls(svgs, camera, redraw) {
  const move = (yaw, pitch, zoom = 0) => {
    camera.yaw = (camera.yaw + yaw) % (2 * Math.PI);
    camera.pitch = Math.max(-1.35, Math.min(1.35, camera.pitch + pitch));
    camera.zoom = clampZoom(camera.zoom + zoom);
    redraw();
  };
  const reset = () => { Object.assign(camera, orbitDefault); redraw(); };
  for (const svg of svgs) {
    let drag = null, gestureZoom = 1;
    svg.classList.add("orbit");
    svg.setAttribute("tabindex", "0");
    svg.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY };
      svg.setPointerCapture(event.pointerId);
    });
    svg.addEventListener("pointermove", (event) => {
      if (drag?.id !== event.pointerId) return;
      move(-(event.clientX - drag.x) * 0.012, (event.clientY - drag.y) * 0.009);
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY };
    });
    svg.addEventListener("lostpointercapture", () => { drag = null; });
    svg.addEventListener("dblclick", reset);
    // The page does not scroll while the pointer is on the model.
    svg.addEventListener("wheel", (event) => {
      event.preventDefault();
      const step = event.deltaMode === 1 ? event.deltaY * 16 : event.deltaY;
      camera.zoom = clampZoom(camera.zoom * Math.exp(-step * (event.ctrlKey ? 0.01 : 0.0015)));
      redraw();
    }, { passive: false });
    svg.addEventListener("gesturestart", (event) => {
      event.preventDefault();
      gestureZoom = camera.zoom;
    });
    svg.addEventListener("gesturechange", (event) => {
      event.preventDefault();
      camera.zoom = clampZoom(gestureZoom * event.scale);
      redraw();
    });
    svg.addEventListener("keydown", (event) => {
      const moves = { ArrowLeft: [0.15, 0], ArrowRight: [-0.15, 0], ArrowUp: [0, 0.12],
        ArrowDown: [0, -0.12], "+": [0, 0, 0.1], "=": [0, 0, 0.1], "-": [0, 0, -0.1] };
      const step = moves[event.key];
      if (!step) return;
      event.preventDefault();
      move(...step);
    });
  }
  return { reset };
}

// The main twin is always the 3D view (the 2D front view was removed).
el("structure").setAttribute("aria-label", "Rotatable 3D model with measured X displacement");
const twinOrbit = orbitControls([el("structure")], orbitCamera, () => {
  if (orbitState) renderStructure(orbitState);
});
el("twinHome").addEventListener("click", () => twinOrbit.reset());

function renderStructure(state) {
  orbitState = state;
  const svg = el("structure");
  svg.replaceChildren();
  svg.setAttribute("viewBox", "0 0 420 330");
  const by = {};
  for (const channel of state.channels) by[channel.channel] = channel;
  const measured = (key) => {
    const channel = by[key];
    return channel && channel.last_valid && channel.last_value !== null
      ? channel.last_value : null;
  };
  // Each layer shows its camera + IMU fused position when there is one: it
  // updates with the IMU between camera frames and bridges a short marker
  // loss. Without a fused value (no IMU, unsynchronized clock) the camera's.
  const value = (key) => {
    const fused = measured(FUSED_PREFIX + key);
    return fused !== null ? fused : measured(key);
  };
  const baseValue = value("BASE");
  const stageRelative = measured("stage_relative_x");
  const stageAbsolute = baseValue !== null && stageRelative !== null
    ? baseValue + stageRelative : null;
  // Floor 1 is fixed to the stage: its position is the camera's FLOOR_1
  // marker, or base + the stage offset Module 1 reports when it is missing.
  const stageFloor = value("FLOOR_1") !== null ? value("FLOOR_1") : stageAbsolute;
  const positions = orbitPositions(baseValue, [stageFloor, value("FLOOR_2"), value("FLOOR_3")]);
  const mode = status?.control_mode ?? "UNKNOWN";
  const modeLabel = status?.source_mode === "simulated" ? "Mock stabilizer" : "Stabilizer (reported)";
  const viewLabel = positions.limited ? "visual travel limited" : "measured X axis";
  el("scaleNote").textContent = `${modeLabel} ${mode} · ${viewLabel}`;
  renderOrbit(svg, buildTwinModel(positions, waitingToStart()));
}

/* --------------------------------------------------------------- readout */
function renderValues(state) {
  const order = {};
  DISPLACEMENT_ORDER.forEach((name, index) => { order[name] = index; });
  // Every layer's acceleration is listed under the acceleration chart; here
  // only the roof's stays, to keep this column short.
  const channels = [...state.channels]
    .filter((c) => c.source !== "fusion")
    .filter((c) => c.quantity !== "acceleration" || c.channel === "roof_accel_x")
    .sort((a, b) => (order[a.channel] ?? 99) - (order[b.channel] ?? 99));

  el("values").innerHTML = channels.map((channel) => {
    const known = channel.last_valid && channel.last_value !== null;
    const color = palette.channel[channel.channel] || palette.muted;
    const name = PRETTY[channel.channel] || channel.channel;
    const frame = channel.reference_frame === "base_relative" ? "vs base"
      : channel.reference_frame === "configured_sensor_x" ? "sensor x" : "";
    const body = known
      ? `<span class="num">${signed(channel.last_value, 2)}<small>${unitText(channel.unit)}</small></span>`
      : `<span class="num gone">${reasonText(channel.last_reason)}</span>`;
    return `<li><span class="name"><i class="swatch" style="background:${color}"></i>
      ${name}${frame ? ` <span class="frame">${frame}</span>` : ""}</span>${body}</li>`;
  }).join("");
}

function renderSummary(metrics) {
  const pick = (channel) => (metrics || []).find((m) => m.channel === channel);
  const rows = [];
  const add = (label, entry, key) => {
    if (!entry) return;
    const available = key === "rms" ? entry.rms_available : true;
    const value = key === "rms" ? entry.rms : entry.peak_abs;
    rows.push(`<div class="row"><span class="label">${label}</span>` + (available && value !== null
      ? `<span class="val">${fmt(value, 2)} <small>${entry.unit}</small></span>`
      : `<span class="val gone">unavailable</span>`) + "</div>");
  };
  const base = pick("BASE"), roof = pick("FLOOR_3");
  add("base input · peak", base, "peak");
  add("base input · RMS", base, "rms");
  add("roof · peak", roof, "peak");
  add("roof · RMS", roof, "rms");
  if (roof) {
    const coverage = roof.coverage === null || roof.coverage === undefined
      ? "—" : `${(roof.coverage * 100).toFixed(1)}%`;
    const weak = roof.coverage !== null && roof.coverage < 0.95;
    rows.push(`<div class="row"><span class="label">roof · coverage</span>
      <span class="val${weak ? " gone" : ""}">${coverage}</span></div>`);
  }
  el("summary").innerHTML = rows.join("")
    || '<div class="row"><span class="label">waiting for samples…</span></div>';
}

/* ----------------------------------------------------------- diagnostics */
function renderHealth(health) {
  el("healthRows").innerHTML = health.map((entry) => {
    const klass = entry.state === "live" ? "ok" : entry.state === "stale" ? "warn" : "bad";
    const age = entry.age_ms === null ? "—" : `${(entry.age_ms / 1000).toFixed(1)} s`;
    return `<tr><td>${entry.source}</td><td class="${klass}">${entry.state}</td>
      <td class="num">${age}</td><td class="num">${entry.accepted}</td>
      <td class="num${entry.rejected ? " warn" : ""}">${entry.rejected}</td>
      <td class="num">${entry.duplicates}</td>
      <td class="num${entry.invalid_measurements ? " warn" : ""}">${entry.invalid_measurements}</td>
      <td class="${entry.synchronized ? "ok" : "warn"}">${entry.synchronized ? "mapped" : "unmapped"}</td></tr>`;
  }).join("") || '<tr><td colspan="8">no sources yet</td></tr>';
}

function renderMetrics(metrics) {
  el("metricRows").innerHTML = (metrics || []).map((entry) => {
    const rms = entry.rms_available ? fmt(entry.rms, 3) : "unavailable";
    const coverage = entry.coverage === null || entry.coverage === undefined
      ? "—" : `${(entry.coverage * 100).toFixed(1)}%`;
    return `<tr><td>${entry.channel}</td><td>${entry.unit}</td>
      <td class="num">${fmt(entry.peak_abs, 3)}</td>
      <td class="num${entry.rms_available ? "" : " warn"}">${rms}</td>
      <td class="num">${coverage}</td>
      <td class="num">${entry.valid_count} / ${entry.invalid_count}</td>
      <td class="warn">${entry.rms_available ? "" : (entry.unavailable_reason || "")}</td></tr>`;
  }).join("") || '<tr><td colspan="7">no buffered channels yet</td></tr>';
}

function renderEvents(payload) {
  const items = [];
  for (const event of (payload.events || []).slice().reverse()) {
    const time = event.trial_t_ms !== null && event.trial_t_ms !== undefined
      ? `${(event.trial_t_ms / 1000).toFixed(2)} s` : "unmapped";
    items.push(`<li class="${event.severity}"><b>${event.kind}</b> · ${event.source} · ${time} · ${event.reason}</li>`);
  }
  for (const rejection of (payload.rejections || []).slice().reverse()) {
    items.push(`<li class="warning"><b>record_rejected</b> · ${rejection.source} · ${rejection.reason}</li>`);
  }
  el("eventList").innerHTML = items.slice(0, 40).join("") || "<li>no events yet</li>";
}

/* -------------------------------------------------------------- top bar */
/* Data that is missing even though its source is live: a lost marker, a lost
 * camera reference, a saturated sensor. The source health alone would call
 * that "nominal". */
function missingData(state) {
  const gone = (state && state.channels || [])
    .filter((c) => !c.last_valid && c.source !== "fusion");
  if (!gone.length) return [];
  const cameraLost = gone.filter((c) => c.last_reason === "reference_lost");
  const notes = [];
  if (cameraLost.length) notes.push("camera reference lost");
  const rest = gone.filter((c) => c.last_reason !== "reference_lost");
  for (const c of rest) notes.push(`${PRETTY[c.channel] || c.channel}: ${reasonText(c.last_reason)}`);
  return notes;
}

function renderChips(payload, health, state) {
  const origin = el("chipOrigin");
  const originLabel = payload.data_origin === "SIMULATED" ? "MOCK SIMULATION" : payload.data_origin;
  origin.textContent = payload.recorded_origin
    ? `${originLabel} · recorded ${payload.recorded_origin}`
    : originLabel;
  origin.className = `chip chip-origin${payload.data_origin === "LIVE" ? " live" : ""}`;

  const control = el("chipControl");
  control.textContent = `control ${payload.control_mode} (reported)`;
  control.className = "chip notMock" + (payload.control_mode === "UNKNOWN" ? " warn" : "");

  // Problems must stay visible even when the diagnostics drawer is shut.
  const live = health.filter((h) => h.state === "live").length;
  const bad = health.filter((h) => h.state === "disconnected").length;
  const stale = health.filter((h) => h.state === "stale").length;
  const unmapped = health.filter((h) => !h.synchronized).length;
  const streams = el("chipStreams");
  const notes = [];
  if (stale) notes.push(`${stale} stale`);
  if (bad) notes.push(`${bad} disconnected`);
  if (unmapped) notes.push(`${unmapped} unmapped`);
  const waiting = waitingToStart();
  streams.textContent = health.length
    ? `${live}/${health.length} live${notes.length ? ` · ${notes.join(" · ")}` : ""}`
    : waiting ? "ready" : "no sources";
  streams.className = "chip notMock" + (bad ? " bad"
    : (stale || unmapped || (!health.length && !waiting)) ? " warn" : " ok");

  const gaps = missingData(state);
  const hint = el("drawerHint");
  const all = [...notes, ...gaps];
  hint.textContent = all.length ? all.join(" · ")
    : waiting ? "ready · press Space to start"
    : !health.length ? "no sources yet"
    : "all sources live, all channels have data";
  hint.className = "drawerHint" + (bad ? " bad" : all.length ? " warn"
    : waiting || !health.length ? "" : " ok");

}

function renderControls(payload) {
  const sim = payload.simulation;
  const simulated = payload.source_mode === "simulated";
  if (sim) {
    const picker = el("waveform");
    if (!picker.options.length && payload.waveform_catalog) {
      picker.innerHTML = payload.waveform_catalog
        .map((w) => `<option value="${w.id}">${w.label}</option>`).join("");
    }
    syncControl("waveform", sim.waveform);
    syncControl("amplitude", sim.amplitude_mm);
    syncControl("frequency", sim.frequency_hz);
    syncControl("controlGain", sim.control_gain);
    syncControl("controlLatency", sim.control_latency_ms);
    const entry = (payload.waveform_catalog || []).find((w) => w.id === sim.waveform);
    el("waveformNote").textContent = entry
      ? `${sim.waveform_label} — ${entry.description}` : "";
    for (const [id, on] of Object.entries(sim.switches || {})) syncControl(id, on);
    el("amplitude").disabled = !simulated || (entry && !entry.uses_amplitude);
    el("frequency").disabled = !simulated || (entry && !entry.uses_frequency);
  }
  syncControl("sourceMode", payload.source_mode);
  // After a page reload in replay mode, show which file is playing.
  if (payload.source_mode === "replay" && payload.replay_path
      && !el("replayPath").value.trim() && document.activeElement !== el("replayPick")) {
    el("replayPath").value = payload.replay_path;
    loadReplayFiles();
  }
  for (const mode of ["simulated", "live", "replay"]) {
    document.body.classList.toggle(`mode-${mode}`, payload.source_mode === mode);
  }
  renderProducers(payload);
  if (payload.source_mode === "simulated") {
    syncControl("controlMode", payload.control_mode === "OFF" ? "off" : "on");
  }
  el("versionBanner").classList.toggle("hidden", payload.server_version === EXPECTED_SERVER);
  for (const id of ["waveform", ...FAULT_IDS]) {
    const control = el(id);
    if (control) control.disabled = !simulated;
  }
  if (!simulated) { el("amplitude").disabled = true; el("frequency").disabled = true; }
  if (payload.recorder_error) el("actionResult").textContent = `recording problem: ${payload.recorder_error}`;
}


/* ------------------------------------------------------ OFF vs ON (A/B) */
/* Every OFF/ON pair arrives in the same stream frame as the live samples it
 * belongs to. Nothing here has a clock of its own: when the stream stops,
 * pauses or loses a marker, this section stops or loses it in the same frame.
 * The only number not taken from data is the model prediction, and it is
 * labelled as a formula. */
const FLOOR_KEYS = ["FLOOR_1", "FLOOR_2", "FLOOR_3"];
const AB_KEYS = ["FLOOR_1", "FLOOR_2", "FLOOR_3", "STAGE"];
const MIN_COVERAGE = 0.6;
const AB_GAP_MS = 250;
const AB_KEEP = 4000;           // pairs kept for charts (~2 min at 33 Hz)
const AB_SPAN_MS = 20000;       // chart span, same as the live charts

let abModel = null;             // from status: formula, window, caveat
let abBuf = null;               // received pairs + cumulative energies
let abLargest = 2;
let streamUp = false;
let abArrivedAt = 0;            // wall time the newest pair was accepted
let lastNumbersAt = 0;

function newAbBuf() {
  const cum = () => ({ e: [0], c: [0] });       // energy and covered time, cumulative
  const buf = { t: [], BASE: [], off: {}, on: {}, cum: { BASE: cum(), off: {}, on: {} },
                trend: { FLOOR_1: [], FLOOR_2: [], FLOOR_3: [] },
                total: { off: {}, on: {}, BASE: { e: 0, c: 0 } } };
  for (const run of ["off", "on"]) {
    for (const key of AB_KEYS) {
      buf[run][key] = [];
      buf.cum[run][key] = cum();
      buf.total[run][key] = { e: 0, c: 0 };
    }
  }
  return buf;
}

/* Same rules as the server's metrics: trapezoid on squared samples, only
 * between two valid samples, never across a gap. */
function addEnergy(values, cum, total, t, i) {
  const n = cum.e.length;
  let de = 0, dc = 0;
  if (i > 0) {
    const a = values[i - 1], b = values[i], dt = t[i] - t[i - 1];
    if (a !== null && b !== null && dt > 0 && dt <= AB_GAP_MS) {
      de = 0.5 * (a * a + b * b) * dt; dc = dt;
    }
  }
  cum.e.push((i > 0 ? cum.e[n - 1] : 0) + de);
  cum.c.push((i > 0 ? cum.c[n - 1] : 0) + dc);
  if (i === 0) { cum.e.length = 1; cum.c.length = 1; }
  if (total) { total.e += de; total.c += dc; }
}

function windowRms(cum, start, end) {
  if (!abBuf || end <= start) return null;
  const covered = cum.c[end] - cum.c[start];
  const span = abBuf.t[end] - abBuf.t[start];
  if (span <= 0 || covered <= 0 || covered / span < MIN_COVERAGE) return null;
  return Math.sqrt((cum.e[end] - cum.e[start]) / covered);
}
const totalRms = (total) => (total.c > 0 ? Math.sqrt(total.e / total.c) : null);
function reductionPct(off, on) {
  if (off === null || on === null || off <= 1e-6) return null;
  return 100 * (off - on) / off;
}

function windowStart(end) {
  const target = abBuf.t[end] - abModel.window_ms;
  if (abBuf.t[0] > target + 1) return null;          // window not filled yet
  let lo = 0, hi = end;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (abBuf.t[mid] < target) lo = mid + 1; else hi = mid; }
  return lo;
}

function floorNow(key, end) {
  const start = end === undefined ? null : windowStart(end);
  if (start === null) return { off: null, on: null, pct: null, warming: true };
  const off = windowRms(abBuf.cum.off[key], start, end);
  const on = windowRms(abBuf.cum.on[key], start, end);
  return { off, on, pct: reductionPct(off, on), warming: false };
}

function ingestAb(pairs) {
  abModel = (status && status.ab_model) || null;
  if (!pairs.length || !abModel) return false;
  if (!abBuf) abBuf = newAbBuf();
  const buf = abBuf;
  for (const pair of pairs) {
    const last = buf.t.length ? buf.t[buf.t.length - 1] : -Infinity;
    if (pair.t <= last) {
      // A slightly late or repeated frame is refused. Time running far
      // backwards means a new run, whatever the run id said: start over.
      if (last - pair.t > 2000) { resetAb(); return ingestAb(pairs.slice(pairs.indexOf(pair))); }
      continue;
    }
    buf.t.push(pair.t);
    abArrivedAt = performance.now();
    buf.BASE.push(pair.BASE);
    const i = buf.t.length - 1;
    addEnergy(buf.BASE, buf.cum.BASE, buf.total.BASE, buf.t, i);
    for (const run of ["off", "on"]) {
      for (const key of AB_KEYS) {
        const v = pair[run][key];
        buf[run][key].push(v);
        if (v !== null && Math.abs(v) > abLargest) abLargest = Math.abs(v);
        addEnergy(buf[run][key], buf.cum[run][key], buf.total[run][key], buf.t, i);
      }
    }
    if (pair.BASE !== null && Math.abs(pair.BASE) > abLargest) abLargest = Math.abs(pair.BASE);
    for (const key of FLOOR_KEYS) buf.trend[key].push(floorNow(key, i).pct);
  }
  // Keep a bounded history. Cumulative arrays stay consistent because only
  // differences between two of their entries are ever used.
  const extra = buf.t.length - AB_KEEP;
  if (extra > 500) {
    const cut = (arr) => arr.splice(0, extra);
    cut(buf.t); cut(buf.BASE); cut(buf.cum.BASE.e); cut(buf.cum.BASE.c);
    for (const run of ["off", "on"]) for (const key of AB_KEYS) {
      cut(buf[run][key]); cut(buf.cum[run][key].e); cut(buf.cum[run][key].c);
    }
    for (const key of FLOOR_KEYS) cut(buf.trend[key]);
  }
  return true;
}

function resetAb() { abBuf = null; abLargest = 2; abBlank = false; }
let abBlank = false;

function drawAbEmpty() {
  drawMini(el("abOff"), "off", -1, palette.off);
  drawMini(el("abOn"), "on", -1, palette.on);
  for (const [id, h] of [["abChart", 160], ["abTrend", 120]]) {
    const { ctx, width, height } = prepCanvas(el(id), h);
    ctx.fillStyle = palette.muted; ctx.textAlign = "center";
    ctx.fillText("waiting for data", width / 2, height / 2);
  }
}

// The OFF and ON structures share one camera: turning either turns both, so
// they are always compared from the same angle.
const abCamera = { ...orbitDefault };
let abMiniIndex = -1;           // frame shown in the OFF / ON pictures
function drawAbMinis() {
  drawMini(el("abOff"), "off", abMiniIndex, palette.off);
  drawMini(el("abOn"), "on", abMiniIndex, palette.on);
}

function drawMini(svg, run, i, accent) {
  if (!abBuf) i = -1;
  abMiniIndex = i;
  svg.replaceChildren();
  svg.setAttribute("viewBox", "0 0 420 330");
  const value = (key) => {
    const v = i < 0 ? null : (key === "BASE" ? abBuf.BASE[i] : abBuf[run][key]?.[i]);
    return v === undefined ? null : v;
  };
  // Before the first frame of a run (start or reset) nothing is missing yet.
  const waiting = waitingToStart();
  // Floor 1 is fixed to the stage: one "stage / floor 1" layer.
  const stageFloor = value("FLOOR_1") !== null ? value("FLOOR_1") : value("STAGE");
  const positions = orbitPositions(value("BASE"), [stageFloor, value("FLOOR_2"), value("FLOOR_3")]);
  renderOrbit(svg, buildTwinModel(positions, waiting), abCamera);
  const roof = value("FLOOR_3");
  svg.appendChild(node("text", { x: 408, y: 24, "text-anchor": "end", "font-size": 14,
    "font-weight": 650, fill: roof === null ? (waiting ? palette.muted : palette.warn) : accent },
    roof === null ? (waiting ? "roof — waiting" : "roof — no data") : `roof ${signed(roof, 1)} mm`));
}
orbitControls([el("abOff"), el("abOn")], abCamera, drawAbMinis);

function prepCanvas(canvas, fallbackH) {
  const ctx = canvas.getContext("2d");
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 600, height = canvas.clientHeight || fallbackH;
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio);
  }
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);
  ctx.font = "11px system-ui, sans-serif";
  // A canvas keeps its text and dash settings between frames; start each
  // frame from the defaults so one drawing cannot shift the next one's labels.
  ctx.textAlign = "left"; ctx.textBaseline = "alphabetic"; ctx.setLineDash([]);
  return { ctx, width, height };
}

function strokeSeries(ctx, xOf, yOf, t, values, from, color, widthPx, dash) {
  ctx.strokeStyle = color; ctx.lineWidth = widthPx; ctx.setLineDash(dash || []);
  ctx.beginPath(); let open = false;
  for (let k = from; k < values.length; k += 1) {
    const v = values[k];
    if (v === null || v === undefined || (k > from && t[k] - t[k - 1] > AB_GAP_MS)) {
      open = false; if (v === null || v === undefined) continue;
    }
    const X = xOf(t[k]), Y = yOf(v);
    if (open) ctx.lineTo(X, Y); else { ctx.moveTo(X, Y); open = true; }
  }
  ctx.stroke(); ctx.setLineDash([]);
}

function firstIndexAfter(tMin) {
  let lo = 0, hi = abBuf.t.length - 1;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (abBuf.t[mid] < tMin) lo = mid + 1; else hi = mid; }
  return lo;
}

// Which layer the OFF/ON time chart shows; chosen in the control panel.
let abLayer = ["FLOOR_3", "FLOOR_2", "FLOOR_1"].includes(readPrefs().abLayer)
  ? readPrefs().abLayer : "FLOOR_3";
const layerName = (key) => (key === "FLOOR_3" ? "roof" : PRETTY[key]);

function drawAbChart() {
  const { ctx, width, height } = prepCanvas(el("abChart"), 160);
  const L = abLayer;
  const pad = { l: 46, r: 12, t: 10, b: 20 };
  const plotW = width - pad.l - pad.r, plotH = height - pad.t - pad.b;
  const t = abBuf.t, tMax = t[t.length - 1], tMin = tMax - AB_SPAN_MS;
  const from = firstIndexAfter(tMin);
  let vMax = 1;
  for (const series of [abBuf.off[L], abBuf.on[L], abBuf.BASE]) {
    for (let k = from; k < series.length; k += 1) {
      const v = series[k]; if (v !== null && Math.abs(v) > vMax) vMax = Math.abs(v);
    }
  }
  vMax *= 1.1;
  const xOf = (ms) => pad.l + ((ms - tMin) / AB_SPAN_MS) * plotW;
  const yOf = (v) => pad.t + plotH / 2 - (v / vMax) * (plotH / 2);
  ctx.lineWidth = 1; ctx.fillStyle = palette.muted;
  for (const v of [-vMax, -vMax / 2, 0, vMax / 2, vMax]) {
    const y = Math.round(yOf(v)) + 0.5;
    ctx.strokeStyle = v === 0 ? palette.axis : palette.grid;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(width - pad.r, y); ctx.stroke();
    ctx.fillText(axisNumber(v, vMax >= 20 ? 0 : 1), 4, y + 3);
  }
  ctx.fillText(`${AB_SPAN_MS / 1000} s · mm`, pad.l, height - 6);
  const stamp = `t = ${(tMax / 1000).toFixed(1)} s`;
  ctx.fillText(stamp, width - pad.r - ctx.measureText(stamp).width, height - 6);
  strokeSeries(ctx, xOf, yOf, t, abBuf.BASE, from, palette.muted, 1, [4, 4]);
  strokeSeries(ctx, xOf, yOf, t, abBuf.off[L], from, palette.off, 1.8);
  strokeSeries(ctx, xOf, yOf, t, abBuf.on[L], from, palette.on, 2.2);
}

function drawAbTrend() {
  const { ctx, width, height } = prepCanvas(el("abTrend"), 120);
  const pad = { l: 46, r: 12, t: 8, b: 18 };
  const plotW = width - pad.l - pad.r, plotH = height - pad.t - pad.b;
  const t = abBuf.t, tMax = t[t.length - 1], tMin = tMax - AB_SPAN_MS;
  const from = firstIndexAfter(tMin);
  let lo = 0, hi = 100;
  for (const key of FLOOR_KEYS) for (let k = from; k < abBuf.trend[key].length; k += 1) {
    const v = abBuf.trend[key][k]; if (v === null) continue;
    lo = Math.min(lo, v); hi = Math.max(hi, v);
  }
  const xOf = (ms) => pad.l + ((ms - tMin) / AB_SPAN_MS) * plotW;
  const yOf = (v) => pad.t + plotH - ((v - lo) / (hi - lo)) * plotH;
  ctx.lineWidth = 1;
  for (const v of [0, 25, 50, 75, 100]) {
    if (v < lo || v > hi) continue;
    const y = Math.round(yOf(v)) + 0.5;
    ctx.strokeStyle = v === 0 ? palette.axis : palette.grid;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(width - pad.r, y); ctx.stroke();
    ctx.fillStyle = palette.muted; ctx.fillText(`${v}%`, 6, y + 3);
  }
  // The ideal reduction: what the formula predicts from the mock controller's
  // gain and latency (an ideal stabilizer, not a measurement).
  // The formula exists only for a single frequency; with any other input
  // there is no ideal line, so its legend entry goes too.
  const idealItem = el("abTrendLegend").querySelector('label[data-ch="trend:IDEAL"]');
  if (idealItem) idealItem.style.display = abModel.predicted_reduction_pct === null ? "none" : "";
  if (abModel.predicted_reduction_pct !== null && !hiddenChannels.has("trend:IDEAL")) {
    ctx.strokeStyle = palette.muted; ctx.lineWidth = 1.2; ctx.setLineDash([4, 4]);
    const y = yOf(abModel.predicted_reduction_pct);
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(width - pad.r, y); ctx.stroke();
    ctx.setLineDash([]);
  }
  // With one input frequency every floor shows the same reduction and the
  // lines coincide. Roof is drawn first as a wide solid line, the others on
  // top dashed and dotted, so all of them stay visible when they overlap.
  for (const key of TREND_ORDER) {
    if (hiddenChannels.has(`trend:${key}`)) continue;
    strokeSeries(ctx, xOf, yOf, t, abBuf.trend[key], from, palette.channel[key],
      TREND_STYLE[key].w, TREND_STYLE[key].dash);
  }
  ctx.setLineDash([]);
  ctx.fillStyle = palette.muted;
  ctx.fillText(`window ${(abModel.window_ms / 1000).toFixed(1)} s · reduction %`, pad.l, height - 4);
}

const pctText = (v) => v === null || v === undefined ? "—"
  : `${v >= 0 ? "−" : "+"}${Math.abs(v).toFixed(1)}%`;
const mmText = (v) => v === null || v === undefined ? "—" : v.toFixed(2);

/* What the section is showing right now, in words. A frozen picture must
 * never look like a moving one. */
function abFreshness(health) {
  const last = abBuf && abBuf.t.length ? abBuf.t[abBuf.t.length - 1] : null;
  const at = last === null ? "" : ` at t = ${(last / 1000).toFixed(1)} s`;
  if (!streamUp) return { text: `frozen${at} — stream disconnected`, klass: "bad", frozen: true, dim: true };
  if (status && status.playback && status.playback.paused) {
    // A pause is the operator's choice: the picture stays in full colour and
    // the band at the top says it is paused.
    return { text: last === null ? "waiting for you to start" : `paused${at}`,
             klass: "paused", frozen: true, dim: false };
  }
  const cv = (health || []).find((h) => h.source === "cv_sim");
  if (!cv || cv.state !== "live") {
    return { text: `frozen${at} — no camera frames (${cv ? cv.state : "waiting"})`,
             klass: "bad", frozen: true, dim: true };
  }
  if (last === null) return { text: "waiting for the first frames…", klass: "", frozen: true, dim: false };
  if (performance.now() - abArrivedAt > 1500) {
    return { text: `frozen${at} — no new OFF/ON frames`, klass: "bad", frozen: true, dim: true };
  }
  return { text: `following the live stream · t = ${(last / 1000).toFixed(1)} s`, klass: "ok",
           frozen: false, dim: false };
}

function renderAbNumbers(fresh) {
  const end = abBuf && abBuf.t.length ? abBuf.t.length - 1 : undefined;
  const roofNow = end === undefined ? { warming: true } : floorNow("FLOOR_3", end);
  const runRoof = abBuf ? reductionPct(totalRms(abBuf.total.off.FLOOR_3),
                                       totalRms(abBuf.total.on.FLOOR_3)) : null;
  let big;
  if (roofNow.warming && waitingToStart()) big = `<div class="big na idle">ready</div>`;
  else if (roofNow.warming) big = `<div class="big na">collecting…</div>`;
  else if (roofNow.pct === null) big = `<div class="big na">insufficient roof data</div>`;
  else big = `<div class="big${roofNow.pct < 0 ? " worse" : ""}${fresh.dim === true ? " frozen" : ""}">${pctText(roofNow.pct)}</div>`;

  const predicted = abModel.predicted_reduction_pct;
  let model = `<br><span class="formula">formula: ${abModel.prediction_note}</span>`;
  if (predicted !== null) {
    let check = "";
    if (runRoof !== null) {
      const diff = Math.abs(predicted - runRoof);
      check = ` <span class="${diff < 0.5 ? "match" : "nomatch"}">${diff < 0.5 ? "✓ data agrees" : "data differs"}</span>`;
    }
    model = `<br>ideal reduction <b>${pctText(predicted)}</b>${check}
      <span class="formula">(formula from gain and latency — not a measurement)</span>`;
  }
  // Say what the percentage measures right next to it. A negative change is
  // less roof vibration; a positive one means the stabilizer made it worse.
  const label = roofNow.pct !== null && roofNow.pct !== undefined && roofNow.pct < 0
    ? "roof vibration<br>increase" : "roof vibration<br>reduction";
  const headline = `<div class="bigRow">${big}<div class="bigLabel">${label}</div></div>`;
  // The explanation lives in the control panel (hidden in presentation mode).
  el("abDetails").innerHTML = `<p>Big number: roof motion over the last
    ${(abModel.window_ms / 1000).toFixed(1)} s, stabilizer ON vs OFF.</p>
    <p>Since this run started: <b>${pctText(runRoof)}</b></p><p>${model.replace(/^<br>/, "")}</p>`;

  const rows = FLOOR_KEYS.map((key) => {
    const now = end === undefined ? { off: null, on: null, pct: null } : floorNow(key, end);
    const run = abBuf ? reductionPct(totalRms(abBuf.total.off[key]), totalRms(abBuf.total.on[key])) : null;
    const label = key === "FLOOR_3" ? "roof" : PRETTY[key];
    return `<tr class="${key === "FLOOR_3" ? "roof" : ""}"><td>${label}</td>
      <td class="off">${mmText(now.off)}</td><td class="on">${mmText(now.on)}</td>
      <td class="now">${pctText(now.pct)}</td><td>${pctText(run)}</td></tr>`;
  }).reverse().join("");

  let transmissibility = "—";
  if (end !== undefined) {
    const start = windowStart(end);
    if (start !== null) {
      const base = windowRms(abBuf.cum.BASE, start, end);
      const off = windowRms(abBuf.cum.off.FLOOR_3, start, end);
      const on = windowRms(abBuf.cum.on.FLOOR_3, start, end);
      if (base && off !== null && on !== null) transmissibility = `${mmText(off / base)} → ${mmText(on / base)}`;
    }
  }
  const runs = FLOOR_KEYS.map((key) => abBuf
    ? reductionPct(totalRms(abBuf.total.off[key]), totalRms(abBuf.total.on[key])) : null);
  const same = runs.every((v) => v !== null) && Math.max(...runs) - Math.min(...runs) < 0.3;
  const floorsNote = same
    ? "Every floor shows the same reduction: one frequency through a linear structure scales all floors alike."
    : "Floors differ when the input mixes frequencies, because the delayed controller cancels slow motion better than fast.";
  el("abNumbers").innerHTML = `<div class="headline">${headline}</div>
    <table class="cmp"><thead><tr><th></th><th class="off">OFF</th><th class="on">ON</th>
    <th>now</th><th>run</th></tr></thead><tbody>${rows}</tbody></table>
    <div class="hint">OFF / ON: RMS in mm over the last ${(abModel.window_ms / 1000).toFixed(1)} s.
      Transmissibility (roof ÷ base): ${transmissibility}</div>
    <div class="hint">${floorsNote}</div>
    <div class="same">✓ one input: both runs are computed from the same base sample at every frame</div>`;
}

function renderAb(payload, newData) {
  const model = payload.status.ab_model;
  el("abSection").hidden = !model;
  if (!model) { abModel = null; resetAb(); return; }
  abModel = model;
  const fresh = abFreshness(payload.health);
  const state = el("abState");
  state.textContent = fresh.text;
  state.className = `abState ${fresh.klass}`;
  // Always a real boolean: toggle(name, undefined) flips the class on every
  // call, which made the section blink.
  el("abSection").classList.toggle("frozen", fresh.dim === true);
  el("abCaveat").textContent = `${model.caveat} Mock controller: gain ${model.control_gain}, `
    + `latency ${model.control_latency_ms} ms. Input: ${model.waveform}; faults: ${model.faults}.`;
  if (!abBuf || !abBuf.t.length) {
    // No pairs in this run yet (a fresh start or a reset): the pictures must
    // empty too, not keep the last run's frame on screen.
    if (!abBlank) { drawAbEmpty(); abBlank = true; }
    renderAbNumbers(fresh);
    return;
  }
  abBlank = false;
  if (!newData) {                       // nothing new arrived: the picture stays put
    if (performance.now() - lastNumbersAt > 500) { lastNumbersAt = performance.now(); renderAbNumbers(fresh); }
    return;
  }
  const i = abBuf.t.length - 1;
  drawMini(el("abOff"), "off", i, palette.off);
  drawMini(el("abOn"), "on", i, palette.on);
  drawAbChart();
  drawAbTrend();
  if (performance.now() - lastNumbersAt > 150) {   // ~7 Hz: readable, not flickering
    lastNumbersAt = performance.now();
    renderAbNumbers(fresh);
  }
}

function drawAbStatic() {
  if (!abModel) return;
  if (!abBuf || !abBuf.t.length) { drawAbEmpty(); return; }
  const i = abBuf.t.length - 1;
  drawMini(el("abOff"), "off", i, palette.off);
  drawMini(el("abOn"), "on", i, palette.on);
  drawAbChart();
  drawAbTrend();
}

const TREND_ORDER = ["FLOOR_3", "FLOOR_2", "FLOOR_1"];
const TREND_STYLE = {
  FLOOR_3: { w: 3.2, dash: [] }, FLOOR_2: { w: 1.6, dash: [7, 4] }, FLOOR_1: { w: 1.6, dash: [2, 3] },
};

function trendSwatch(key) {
  const st = TREND_STYLE[key];
  return `<svg class="sw" width="22" height="8" aria-hidden="true"><line x1="1" y1="4" x2="21" y2="4"
    stroke="${palette.channel[key]}" stroke-width="${Math.min(st.w, 2.6)}"
    stroke-dasharray="${st.dash.join(" ")}"/></svg>`;
}

function renderAbLegends() {
  el("abLegend").innerHTML = `<span><i style="background:${palette.off}"></i>${layerName(abLayer)}, OFF</span>
    <span><i style="background:${palette.on}"></i>${layerName(abLayer)}, ON</span>
    <span><i style="background:${palette.muted}"></i>base input (same in both)</span>`;
  // Checkboxes like the charts above: shown in control mode, hidden with F.
  el("abTrendLegend").innerHTML = TREND_ORDER.map((key) => {
    const name = key === "FLOOR_3" ? "roof" : PRETTY[key];
    const off = hiddenChannels.has(`trend:${key}`);
    return `<label data-ch="trend:${key}" class="${off ? "off" : ""}" title="show or hide ${name}">
      <input type="checkbox" class="lgToggle"${off ? "" : " checked"}>${trendSwatch(key)}
      <span class="nm">${name}</span></label>`;
  }).join("") + (() => {
    const off = hiddenChannels.has("trend:IDEAL");
    return `<label data-ch="trend:IDEAL" class="${off ? "off" : ""}"
      title="what the formula predicts for an ideal stabilizer with this gain and latency">
      <input type="checkbox" class="lgToggle"${off ? "" : " checked"}><svg class="sw" width="22" height="8"
      aria-hidden="true"><line x1="1" y1="4" x2="21" y2="4" stroke="${palette.muted}" stroke-width="1.4"
      stroke-dasharray="4 4"/></svg><span class="nm">ideal reduction</span></label>`;
  })();
}

/* -------------------------------------------------------------- refresh */
let runId = null;

function repaint(payload) {
  status = payload.status;
  if (status.run_id !== runId) {
    // The source was restarted - from this page or any other. Two runs must
    // never blend in one chart, and the OFF/ON pair belongs to the new input.
    if (runId !== null) { series.clear(); resetAb(); }
    runId = status.run_id;
  }
  windowSpanMs = status.view.window_span_ms || 20000;
  configuredPxPerMm = status.view.px_per_mm || 6;

  ingest(payload.points || []);
  const newAb = ingestAb(payload.ab_points || []);
  renderChips(status, payload.health, payload.state);
  renderControls(status);
  renderPlayback(status);
  renderStructure(payload.state);
  renderValues(payload.state);
  renderHealth(payload.health);
  renderEvents(status);
  renderEffects(payload.state, payload.health, status);
  renderAb(payload, newAb);
  renderRecords(status);
  renderFusionStats(status);

  const displacement = displacementSeries();
  const acceleration = accelerationSeries();
  drawChart(el("dispChart"), shown(displacement), "mm");
  renderLegend(el("dispLegend"), displacement);
  drawChart(el("accelChart"), shown(acceleration), "m/s²");
  renderLegend(el("accelLegend"), acceleration);
  drawFusion();
}

async function post(route, body) {
  let response;
  try {
    response = await fetch(route, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
  } catch (error) {
    throw new Error("the dashboard server is not reachable");
  }
  let payload = {};
  try { payload = await response.json(); } catch (error) { /* keep the status code */ }
  if (response.status === 404) {
    throw new Error("the server does not know this request - it is older than this page; restart it");
  }
  if (!response.ok) throw new Error(payload.error || `request failed (${response.status})`);
  return payload;
}

async function refreshMetrics() {
  try {
    const payload = await (await fetch("/api/metrics")).json();
    renderMetrics(payload.metrics);
    renderSummary(payload.metrics);
  } catch (error) { /* a failed poll must not break the live view */ }
}

function connect() {
  const stream = new EventSource("/api/stream");
  stream.onmessage = (message) => {
    streamUp = true;
    try { repaint(JSON.parse(message.data)); }
    catch (error) { /* one malformed frame must not stop the stream */ }
  };
  stream.onerror = () => {
    streamUp = false;
    // Say it in the comparison too, where the picture is now frozen.
    const state = el("abState");
    if (state) {
      const last = abBuf && abBuf.t.length ? abBuf.t[abBuf.t.length - 1] : null;
      state.textContent = `frozen${last === null ? "" : ` at t = ${(last / 1000).toFixed(1)} s`} — stream disconnected`;
      state.className = "abState bad";
      el("abSection").classList.add("frozen");
    }
    const chip = el("chipStreams");
    chip.textContent = "stream disconnected — values are stale";
    chip.className = "chip bad";
  };
}

/* -------------------------------------------------------- pause / resume */
let pauseHeldUntil = 0;     // ignore stream frames sent before the server answered
let bandNoteUntil = 0;       // a short note in the pause band, e.g. "cannot pause"

// The run is set up but the operator has not started it yet.
function waitingToStart() {
  return Boolean(status && status.playback && status.playback.paused) && latestTime() === null;
}

function latestTime() {
  let t = -Infinity;
  for (const entry of series.values()) {
    const last = entry.points[entry.points.length - 1];
    if (last && last.t > t) t = last.t;
  }
  return Number.isFinite(t) ? t : null;
}

function showPaused(paused, pausable) {
  const button = el("pauseToggle");
  button.classList.toggle("paused", paused);
  button.textContent = paused ? "▶" : "❚❚";
  button.disabled = !pausable;
  button.title = !pausable ? "Canlı veri duraklatılamaz"
    : paused ? "Devam et (Space)" : "Duraklat (Space)";
  if (performance.now() < bandNoteUntil) return;
  // A pause has to be obvious from the back of a room, so it is a band
  // across the top of the page.
  const band = el("pauseBand");
  band.classList.toggle("hidden", !paused);
  if (paused) {
    const t = latestTime();
    const what = status && status.source_mode === "replay" ? "replay" : "simulation";
    // Nothing has run yet: the dashboard is waiting for the operator.
    band.textContent = t === null
      ? `▶  READY  ·  press Space to start the ${what}`
      : `❚❚  PAUSED at t = ${(t / 1000).toFixed(2)} s  ·  press Space to continue`;
  }
}

function renderPlayback(payload) {
  if (performance.now() < pauseHeldUntil) return;
  const playback = payload.playback || { pausable: false, paused: false };
  showPaused(Boolean(playback.paused), Boolean(playback.pausable));
}

async function togglePause() {
  const playback = (status && status.playback) || {};
  if (!playback.pausable) {
    const band = el("pauseBand");
    band.textContent = "live data cannot be paused: the other modules keep running";
    band.classList.remove("hidden");
    bandNoteUntil = performance.now() + 1800;
    setTimeout(() => { if (performance.now() >= bandNoteUntil) band.classList.add("hidden"); }, 1900);
    return;
  }
  const want = !el("pauseToggle").classList.contains("paused");
  showPaused(want, true);                       // answer the key press at once
  pauseHeldUntil = performance.now() + 5000;
  try {
    const result = await post("/api/playback", { paused: want });
    showPaused(Boolean(result.paused), Boolean(result.pausable));
  } catch (error) {
    el("actionResult").textContent = `pause failed: ${error.message}`;
  } finally {
    pauseHeldUntil = performance.now() + SETTLE_MS;
  }
}

async function resetRun() {
  if (!(status && status.playback && status.playback.pausable)) return;
  showPaused(true, true);
  pauseHeldUntil = performance.now() + 5000;
  try {
    await post("/api/reset", {});
    el("actionResult").textContent = "reset to t = 0 · press Space to start";
  } catch (error) {
    el("actionResult").textContent = `reset failed: ${error.message}`;
  } finally {
    pauseHeldUntil = performance.now() + SETTLE_MS;
  }
}

/* -------------------------------------------------------------- actions */
const NUMBER_CONTROLS = ["amplitude", "frequency", "controlGain", "controlLatency"];
const SOURCE_CONTROLS = ["sourceMode", "controlMode", "waveform", "amplitude", "frequency",
  "controlGain", "controlLatency"];

function applySource() {
  hold(SOURCE_CONTROLS);
  el("sourceError").textContent = "";
  const body = {
    source_mode: el("sourceMode").value,
    simulated_control_on: el("controlMode").value === "on",
    simulated_waveform: el("waveform").value || "sine",
    simulated_base_amplitude_mm: Number(el("amplitude").value) || 0,
    simulated_frequency_hz: Number(el("frequency").value) || 0.7,
    mock_control_gain: Number(el("controlGain").value),
    mock_control_latency_ms: Number(el("controlLatency").value),
  };
  for (const id of FAULT_IDS) body[id] = el(id).checked;
  if (body.source_mode === "replay") body.replay_path = el("replayPath").value;
  let failed = false;
  return post("/api/source", body).then(() => {
    series.clear();                       // never blend two inputs in one series
    el("actionResult").textContent = "source applied; buffers cleared";
  }).catch((error) => {
    failed = true;
    el("sourceError").textContent = `Not applied: ${error.message}.`;
  }).finally(() => setTimeout(() => {
    release(SOURCE_CONTROLS);
    // A rejected replay path stays on screen to be corrected.
    if (failed && body.source_mode === "replay") pending.set("sourceMode", "replay");
  }, SETTLE_MS));
}

function renderProducers(payload) {
  const card = el("producersCard");
  const live = payload.source_mode === "live";
  card.hidden = !live;
  if (!live) return;
  const now = performance.now();
  el("producerList").innerHTML = (payload.producers || []).map((p) => {
    const klass = p.state === "connected" ? "ok" : p.state === "connecting" ? "warn" : "bad";
    const contract = p.contract === "ready"
      ? "contract ready" : `<span class="pending">contract ${p.contract}</span>`;
    const error = p.last_error ? `<div class="meta bad">${p.last_error}</div>` : "";
    return `<li><div class="top"><span class="name">${p.label}</span>
      <span class="st ${klass}">${p.state}</span></div>
      <div class="meta">${p.endpoint} · ${p.lines || 0} lines · ${contract}</div>${error}</li>`;
  }).join("") || "<li>no producers enabled</li>";
}

let faultRequest = Promise.resolve();
let faultsInFlight = 0;
// A status frame built just before the server applied a change can still be
// on its way; hold the user's choice a moment past the answer.
const SETTLE_MS = 400;

function applyFaults() {
  // Requests are sent in order, each with every switch as it stands, so a
  // quick on-off-on can never be applied out of order.
  hold(FAULT_IDS);
  faultsInFlight += 1;
  el("faultError").textContent = "";
  const body = {};
  for (const id of FAULT_IDS) body[id] = el(id).checked;
  let failed = false;
  faultRequest = faultRequest.then(() => post("/api/faults", body)).then((result) => {
    // Charts are kept: the point is to see before, during and after.
    if (result.restarted) series.clear();
  }).catch((error) => {
    // The fault was NOT changed on the server. Say so; the next status frame
    // puts the switches back to what is really running.
    failed = true;
    el("faultError").textContent = `Not applied: ${error.message}.`;
  }).finally(() => {
    faultsInFlight -= 1;
    const done = () => { if (faultsInFlight === 0) release(FAULT_IDS); };
    if (failed) done(); else setTimeout(done, SETTLE_MS);
  });
  return faultRequest;
}

function renderEffects(state, health, payload) {
  const by = {};
  for (const c of state.channels) by[c.channel] = c;
  const source = {};
  for (const h of health) source[h.source] = h;
  const sim = payload.simulation || { switches: {} };
  const on = (id) => Boolean(sim.switches && sim.switches[id]);
  const put = (id, text, klass) => {
    const node = el(`eff_${id}`);
    if (!node) return;
    node.textContent = on(id) ? text : "";
    node.className = `effect ${klass || ""}`;
  };
  const roof = by.FLOOR_3;
  put("fault_marker_loss", roof && !roof.last_valid ? "→ roof: no data" : "→ roof: tracking", roof && !roof.last_valid ? "hit" : "ok");
  const base = by.BASE;
  put("fault_reference_loss", base && !base.last_valid ? "→ all camera targets: no data" : "→ camera: tracking", base && !base.last_valid ? "bad" : "ok");
  const imu = source.imu_sim;
  put("fault_imu_dropout", imu ? `→ IMU ${imu.state}${imu.age_ms !== null ? `, silent ${(imu.age_ms / 1000).toFixed(1)} s` : ""}` : "→ IMU: no samples", imu && imu.state === "live" ? "ok" : "bad");
  put("fault_imu_saturation", imu ? `→ ${imu.invalid_measurements} saturated samples excluded` : "", "hit");
  put("fault_duplicates", `→ ${payload.duplicates} duplicates counted once`, payload.duplicates ? "hit" : "");
  put("fault_unmapped_imu_clock", imu && !imu.synchronized ? "→ IMU kept off the shared timeline" : "→ waiting", "hit");
}

function wire() {
  el("themeToggle").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    applyTheme(next);
    writePrefs({ theme: next });
  });
  el("focusToggle").addEventListener("click", () =>
    setFocus(!document.body.classList.contains("focus")));
  window.addEventListener("keydown", (event) => {
    // Only fields that take text keep Space and F for themselves. A focused
    // checkbox or button does not: after ticking a fault, Space must pause,
    // not untick the fault again.
    const target = event.target;
    const typing = target.tagName === "TEXTAREA" || target.tagName === "SELECT"
      || (target.tagName === "INPUT" && !["checkbox", "radio", "button", "submit"].includes(target.type));
    if (typing || event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key === "f") setFocus(!document.body.classList.contains("focus"));
    if (event.key === "r" && !event.repeat) resetRun();
    if (event.code === "Space" || event.key === " ") {
      event.preventDefault();       // no page scroll, no click on a focused button
      if (!event.repeat) togglePause();
    }
  });
  el("resetRun").addEventListener("click", (event) => {
    event.currentTarget.blur();
    resetRun();
  });
  el("pauseToggle").addEventListener("click", (event) => {
    event.currentTarget.blur();     // so a later Space is not also a click
    togglePause();
  });
  window.addEventListener("resize", () => requestAnimationFrame(fitTwin));

  el("applySource").addEventListener("click", applySource);
  el("waveform").addEventListener("change", applySource);
  // Typed numbers apply themselves shortly after the last keystroke, and at
  // once on Enter or leaving the field. Until then the field is held, so the
  // status stream cannot put the old value back while you type.
  let numberTimer = null;
  const scheduleApply = (delay) => {
    clearTimeout(numberTimer);
    numberTimer = setTimeout(() => { numberTimer = null; applySource(); }, delay);
  };
  for (const id of NUMBER_CONTROLS) {
    el(id).addEventListener("input", () => {
      pending.set(id, readControl(id));
      if (el(id).value !== "") scheduleApply(900);
    });
    el(id).addEventListener("change", () => {
      if (el(id).value === "") { pending.delete(id); return; }
      scheduleApply(120);
    });
  }
  for (const id of FAULT_IDS) el(id).addEventListener("change", applyFaults);
  el("controlMode").addEventListener("change", applySource);
  el("sourceMode").addEventListener("change", () => {
    // Replay needs a file first: show the file list and wait for a choice
    // instead of applying an empty path.
    const replay = el("sourceMode").value === "replay";
    el("replayField").classList.toggle("show", replay);
    if (replay) loadReplayFiles();
    if (replay && !el("replayPath").value.trim()) {
      // Keep "Replay" in the select while a file is chosen; the next Apply
      // (or switching back) releases it.
      pending.set("sourceMode", "replay");
      el("actionResult").textContent = "choose a file to replay";
      el("replayPick").focus();
      return;
    }
    applySource();
  });
  el("replayPick").addEventListener("change", () => {
    const value = el("replayPick").value;
    const other = value === OTHER_FILE;
    el("replayPath").classList.toggle("hidden", !other);
    if (other) {
      el("replayPath").value = "";
      el("actionResult").textContent = "type the full path, then press Enter or Apply";
      el("replayPath").focus();
      return;
    }
    if (!value) return;
    el("replayPath").value = value;
    // Let Space start playback at once instead of reopening this list.
    el("replayPick").blur();
    applySource();
  });
  loadReplayFiles();
  el("replayPath").addEventListener("keydown", (event) => {
    if (event.key === "Enter") applySource();
  });

}

/* --------------------------------------------------------- replay files */
// Files under test-data/ (other modules' test outputs) and examples/, offered
// as a list so nobody types a path during a demo. "Other file" still takes
// any path.
const OTHER_FILE = "__other__";

function loadReplayFiles() {
  return fetch("/api/replay-files").then((r) => r.json()).then(({ files }) => {
    const pick = el("replayPick");
    const current = el("replayPath").value.trim();
    pick.textContent = "";
    pick.append(new Option("Choose a file…", ""));
    const groups = new Map();
    for (const file of files || []) {
      if (!groups.has(file.group)) {
        const group = document.createElement("optgroup");
        group.label = file.group;
        groups.set(file.group, group);
        pick.append(group);
      }
      const kb = Math.max(1, Math.round(file.bytes / 1024));
      groups.get(file.group).append(new Option(`${file.name} (${kb} KB)`, file.path));
    }
    pick.append(new Option("Other file (type a path)…", OTHER_FILE));
    const known = (files || []).some((f) => f.path === current);
    if (known) pick.value = current;
    else if (current) pick.value = OTHER_FILE;
    else pick.value = "";
    el("replayPath").classList.toggle("hidden", pick.value !== OTHER_FILE);
  }).catch(() => {});
}

/* ------------------------------------------------------------- records */
// Two runs with the same shaking - stabilizer OFF, then ON - kept together
// in records/<id>/. The OFF/ON word is the operator's label; the motor is
// switched on Module 1, never from here.
let recState = null;          // status.records
let recCompare = null;        // /api/record/compare for the loaded record
let recCompareKey = null;

const secText = (ms) => (ms === null || ms === undefined ? "—" : `${(ms / 1000).toFixed(1)} s`);

function closePops(except) {
  for (const id of ["createPanel", "loadPanel"]) {
    if (id !== except) el(id).classList.add("hidden");
  }
  el("createRecordBtn").classList.toggle("open", !el("createPanel").classList.contains("hidden"));
  el("loadRecordBtn").classList.toggle("open", !el("loadPanel").classList.contains("hidden"));
}

function togglePop(id) {
  const open = el(id).classList.contains("hidden");
  closePops(id);
  el(id).classList.toggle("hidden", !open);
  closePops(open ? id : null);
  if (open && id === "loadPanel") refreshRecordList();
  if (open && id === "createPanel" && !(recState && recState.active)) el("recordName").focus();
}

function runStateText(run, info, recording, recordingS) {
  if (recording) return { text: `● recording ${recordingS.toFixed(1)} s`, klass: "live" };
  if (!info) return { text: "not recorded", klass: "" };
  if (info.recording) return { text: "interrupted", klass: "" };
  if (!info.has_data) return { text: "no data was received · record again", klass: "warn" };
  return { text: `✓ ${secText(info.duration_ms)} · ${info.sample_count} samples`
    + (info.complete === false ? " · INCOMPLETE" : ""), klass: "done" };
}

function renderRecords(payload) {
  recState = payload.records || null;
  const rec = recState || {};
  const recording = payload.recording;

  const chip = el("chipRec");
  chip.classList.toggle("hidden", !(recording && rec.recording_run));
  if (recording && rec.recording_run) {
    chip.textContent = `● REC ${rec.active ? rec.active.name : ""} · ${rec.recording_run.toUpperCase()} run · `
      + `${(recording.elapsed_s || 0).toFixed(1)} s`;
  }

  const loaded = rec.loaded;
  document.body.classList.toggle("recLoaded", Boolean(loaded));
  el("chipLoaded").classList.toggle("hidden", !loaded);
  if (loaded) {
    el("loadedName").textContent = `RECORD ${loaded.name}`;
    for (const run of ["off", "on"]) {
      const button = el(run === "off" ? "playOff" : "playOn");
      button.className = `segBtn ${run}${loaded.run === run ? " sel" : ""}`;
      button.disabled = !loaded.runs[run];
      button.title = loaded.runs[run] ? `Play the ${run.toUpperCase()} run` : `no ${run.toUpperCase()} run`;
    }
  }

  const active = rec.active;
  el("createStart").classList.toggle("hidden", Boolean(active));
  el("createRuns").classList.toggle("hidden", !active);
  if (active) {
    el("activeName").textContent = active.name;
    for (const run of ["off", "on"]) {
      const isRec = rec.recording_run === run;
      const state = runStateText(run, active.runs[run], isRec, (recording && recording.elapsed_s) || 0);
      const stateEl = el(run === "off" ? "stateOff" : "stateOn");
      const inputText = active.input_text && active.runs[run] ? ` · input ${active.input_text[run]}` : "";
      stateEl.textContent = state.text + inputText;
      stateEl.className = `runState ${state.klass}`;
      const button = document.querySelector(`.runBtn[data-run="${run}"]`);
      button.textContent = isRec ? "■ Stop" : active.runs[run] ? "● Record again" : "● Record";
      button.classList.toggle("stop", isRec);
      button.disabled = Boolean(rec.recording_run && !isRec);
    }
    el("loadActive").disabled = !active.complete || Boolean(rec.recording_run);
    el("closeRecord").disabled = Boolean(rec.recording_run);
  }
  renderRecSection(loaded);
}

async function recordAction(route, body, errorId) {
  if (errorId) el(errorId).textContent = "";
  try {
    return await post(route, body || {});
  } catch (error) {
    if (errorId) el(errorId).textContent = error.message;
    return null;
  }
}

async function refreshRecordList() {
  el("loadError").textContent = "";
  let payload;
  try {
    payload = await (await fetch("/api/records")).json();
  } catch (error) {
    el("loadError").textContent = "the dashboard server is not reachable";
    return;
  }
  el("recordsRoot").textContent = `Folder: ${payload.root}`;
  const live = status && status.source_mode === "live";
  const items = (payload.records || []).map((record) => {
    const runText = ["off", "on"].map((run) => {
      const info = record.runs[run];
      return `${run.toUpperCase()} ${info && info.has_data ? `✓ ${secText(info.duration_ms)}` : "—"}`;
    }).join(" · ");
    const date = (record.created_utc || "").replace("T", " ").slice(0, 16);
    const button = (run) => `<button type="button" class="${run}" data-load="${record.id}" data-run="${run}"
      ${record.runs[run] && record.runs[run].has_data ? "" : "disabled"}>${run.toUpperCase()}</button>`;
    const resume = live && !record.complete
      ? `<button type="button" data-resume="${record.id}">continue</button>` : "";
    return `<div class="recItem${record.origin === "live" ? "" : " mock"}">
      <span class="nm">${record.name}</span>
      <span class="acts">${resume}${button("off")}${button("on")}</span>
      <span class="meta">${date} UTC · ${runText}</span></div>`;
  });
  el("recordList").innerHTML = items.join("")
    || `<p class="hint">No records yet. Make one with “Create new record” in Live mode.</p>`;
}

function renderRecSection(loaded) {
  const section = el("recSection");
  section.classList.toggle("hidden", !loaded);
  if (!loaded) { recCompare = null; recCompareKey = null; return; }
  const key = loaded.id;
  if (recCompareKey === key) return;
  recCompareKey = key;
  recCompare = null;
  el("recHeadline").innerHTML = `<div class="bigRow"><div class="big na idle">loading…</div></div>`;
  fetch(`/api/record/compare?id=${encodeURIComponent(key)}`)
    .then((response) => response.json())
    .then((data) => { if (recCompareKey === key) { recCompare = data; drawRecSection(); } })
    .catch(() => { el("recHeadline").textContent = "could not read the record"; });
}

function drawRecSection() {
  const data = recCompare;
  if (!data) return;
  const record = data.record || {};
  const runs = record.runs || {};
  const isLive = ["off", "on"].every((run) => runs[run] && runs[run].origin === "live");
  el("recOrigin").textContent = isLive ? "LIVE MEASUREMENT" : "MOCK EXAMPLE";
  el("recOrigin").className = `chip chip-origin${isLive ? " live" : ""}`;
  el("recSub").textContent = `${record.name || record.id} · two recorded runs`;

  if (!data.available) {
    el("recHeadline").innerHTML = `<div class="bigRow"><div class="big na">${data.reason}</div></div>
      <div class="what">record the missing run to compare</div>`;
    el("recTable").innerHTML = "";
    el("recWarnings").innerHTML = "";
    el("recLegend").innerHTML = "";
    el("recCaveat").textContent = "";
    prepCanvas(el("recChart"), 200);
    return;
  }
  const reduction = (floor) => (floor && floor.change_pct !== null ? -floor.change_pct : null);
  const roof = data.floors.find((f) => f.channel === "FLOOR_3");
  const roofRed = reduction(roof);
  const big = roofRed === null ? `<div class="big na">insufficient roof data</div>`
    : `<div class="big${roofRed < 0 ? " worse" : ""}">${pctText(roofRed)}</div>`;
  const label = roofRed !== null && roofRed < 0 ? "roof vibration<br>increase" : "roof vibration<br>reduction";
  el("recHeadline").innerHTML = `<div class="bigRow">${big}<div class="bigLabel">${label}</div></div>
    <div class="what">roof motion, RMS over the aligned window, ON vs OFF</div>
    <div class="run">base input RMS: OFF <b>${mmText(data.base.off.rms)}</b> · ON <b>${mmText(data.base.on.rms)}</b> mm</div>`;

  const rows = [...data.floors].reverse().map((floor) => {
    const name = floor.channel === "FLOOR_3" ? "roof" : PRETTY[floor.channel];
    return `<tr class="${floor.channel === "FLOOR_3" ? "roof" : ""}"><td>${name}</td>
      <td class="off">${mmText(floor.off.rms)}</td><td class="on">${mmText(floor.on.rms)}</td>
      <td class="now">${pctText(reduction(floor))}</td>
      <td>${mmText(floor.off.peak)} → ${mmText(floor.on.peak)}</td></tr>`;
  }).join("");
  el("recTable").innerHTML = `<table class="cmp"><thead><tr><th></th><th class="off">OFF RMS</th>
    <th class="on">ON RMS</th><th>change</th><th>peak OFF → ON</th></tr></thead><tbody>${rows}
    <tr><td>base input</td><td>${mmText(data.base.off.rms)}</td><td>${mmText(data.base.on.rms)}</td>
    <td>—</td><td>${mmText(data.base.off.peak)} → ${mmText(data.base.on.peak)}</td></tr></tbody></table>
    <div class="hint">All values in mm, after removing each channel's mean. ${windowText(data.window)}</div>
    <div class="hint">Input: OFF ${(record.input_text || {}).off || "unknown"} · ON ${(record.input_text || {}).on || "unknown"}</div>`;

  const warnings = data.warnings || [];
  el("recWarnings").innerHTML = warnings.length
    ? warnings.map((w) => `<li>${w}</li>`).join("")
    : `<li class="ok">same base input within 25 %, both runs complete and labelled as reported</li>`;
  el("recLegend").innerHTML = `<span><i style="background:${palette.off}"></i>roof, OFF run</span>
    <span><i style="background:${palette.on}"></i>roof, ON run</span>
    <span><i style="background:${palette.muted}"></i>base input, OFF run (dashed) / ON run (dotted)</span>`;
  el("recCaveat").textContent = "OFF and ON are two separate runs. Shaking by hand or by a table "
    + "never repeats exactly, so the base input of both runs is shown next to the result: "
    + "the reduction can only be credited to the stabilizer when the inputs match.";
  drawRecChart();
}

// Both runs are compared (and played) over the same stretch of shaking: each
// starts at its own shaking onset, and the longer one is cut at the end.
function windowText(w) {
  if (!w) return "";
  const part = (run) => {
    const x = w[run];
    const cut = x.recorded_ms - x.end_ms;
    return `${run.toUpperCase()} from ${secText(x.start_ms)}`
      + (cut > 300 ? `, last ${secText(cut)} cut` : "");
  };
  return `Compared over ${secText(w.length_ms)} of shaking in both runs (${part("off")}; ${part("on")}).`;
}

function drawRecChart() {
  if (!recCompare || !recCompare.series) return;
  const { ctx, width, height } = prepCanvas(el("recChart"), 200);
  const pad = { l: 46, r: 12, t: 10, b: 20 };
  const plotW = width - pad.l - pad.r, plotH = height - pad.t - pad.b;
  const lines = [
    [recCompare.series.off.BASE, palette.muted, 1, [4, 4]],
    [recCompare.series.on.BASE, palette.muted, 1, [1, 3]],
    [recCompare.series.off.FLOOR_3, palette.off, 1.6],
    [recCompare.series.on.FLOOR_3, palette.on, 2],
  ];
  let tMax = 1, vMax = 1;
  for (const [points] of lines) for (const [t, v] of points || []) {
    tMax = Math.max(tMax, t); if (v !== null) vMax = Math.max(vMax, Math.abs(v));
  }
  vMax *= 1.1;
  const xOf = (t) => pad.l + (t / tMax) * plotW;
  const yOf = (v) => pad.t + plotH / 2 - (v / vMax) * (plotH / 2);
  ctx.strokeStyle = palette.grid; ctx.lineWidth = 1;
  ctx.fillStyle = palette.muted; ctx.textAlign = "right";
  for (const v of [-vMax / 1.1, 0, vMax / 1.1]) {
    ctx.beginPath(); ctx.moveTo(pad.l, yOf(v)); ctx.lineTo(width - pad.r, yOf(v)); ctx.stroke();
    ctx.fillText(axisNumber(v), pad.l - 6, yOf(v) + 3.5);
  }
  ctx.textAlign = "left";
  ctx.fillText("mm · time since the shaking started in each run", pad.l, height - 5);
  ctx.textAlign = "right";
  ctx.fillText(`${(tMax / 1000).toFixed(1)} s`, width - pad.r, height - 5);
  for (const [points, color, w, dash] of lines) {
    if (!points || !points.length) continue;
    strokeSeries(ctx, xOf, yOf, points.map((p) => p[0]), points.map((p) => p[1]), 0, color, w, dash);
  }
}

/* --------------------------------------------------------------- fusion */
/* One layer, three estimates of the same displacement: what the camera
 * measured, the IMU integrated twice on its own, and the two fused. */
let fusionLayer = ["FLOOR_3", "FLOOR_2", "FLOOR_1", "BASE"].includes(readPrefs().fusionLayer)
  ? readPrefs().fusionLayer : "FLOOR_3";
const FUSION_LINES = [
  { key: "cam", label: "camera (M3)", channel: (L) => L, source: (s) => s !== "fusion" },
  { key: "imu", label: "IMU only, integrated twice (M2)", channel: (L) => IMU_ONLY_PREFIX + L,
    source: (s) => s === "fusion" },
  { key: "fused", label: "fused (camera + IMU)", channel: (L) => FUSED_PREFIX + L,
    source: (s) => s === "fusion" },
];

function fusionStyle(key) {
  if (key === "cam") return { color: palette.muted, width: 3.2, dash: [] };
  if (key === "imu") return { color: palette.accel, width: 1.5, dash: [5, 4] };
  return { color: palette.channel[fusionLayer] || palette.ink, width: 1.6, dash: [] };
}

function fusionEntries() {
  return FUSION_LINES.map((line) => {
    const channel = line.channel(fusionLayer);
    const entry = [...series.values()].find((e) => e.channel === channel && line.source(e.source));
    return entry ? { ...entry, key: line.key, ...fusionStyle(line.key) } : null;
  }).filter(Boolean);
}

function drawFusion() {
  const canvas = el("fusionChart");
  if (!canvas) return;
  const entries = fusionEntries().filter((e) => !hiddenChannels.has(`fusion:${e.key}`));
  drawChart(canvas, entries, "mm");
  const legend = el("fusionLegend");
  const keys = FUSION_LINES.map((l) => l.key + (hiddenChannels.has(`fusion:${l.key}`) ? "-" : "")).join(",")
    + fusionLayer + (palette.muted || "");
  if (legend.dataset.keys === keys) return;
  legend.dataset.keys = keys;
  legend.innerHTML = FUSION_LINES.map((line) => {
    const st = fusionStyle(line.key);
    const off = hiddenChannels.has(`fusion:${line.key}`);
    return `<label data-ch="fusion:${line.key}" class="${off ? "off" : ""}" title="show or hide ${line.label}">
      <input type="checkbox" class="lgToggle"${off ? "" : " checked"}><svg class="sw" width="22" height="8"
      aria-hidden="true"><line x1="1" y1="4" x2="21" y2="4" stroke="${st.color}" stroke-width="${Math.min(st.width, 3)}"
      stroke-dasharray="${st.dash.join(" ")}"/></svg><span class="nm">${line.label}</span></label>`;
  }).join("");
}

/* Root-mean-square difference to the camera over the visible window, at the
 * camera's own timestamps (the camera is the drift-free reference). */
function fusionError(entry, camera) {
  if (!entry || !camera) return null;
  const tMin = camera.points.length ? camera.points[camera.points.length - 1].t - windowSpanMs : 0;
  const at = new Map();
  for (const p of entry.points) if (p.v !== null && p.t >= tMin) at.set(p.t, p.v);
  let sum = 0, n = 0;
  for (const p of camera.points) {
    if (p.t < tMin || p.v === null || !at.has(p.t)) continue;
    const d = at.get(p.t) - p.v; sum += d * d; n += 1;
  }
  return n >= 10 ? Math.sqrt(sum / n) : null;
}

function renderFusionStats(st) {
  const info = st && st.fusion;
  if (!info) return;
  el("fusionWc").textContent = info.crossover_hz;
  const layer = (info.layers || {})[fusionLayer];
  const entries = Object.fromEntries(fusionEntries().map((e) => [e.key, e]));
  const fused = fusionError(entries.fused, entries.cam);
  const imu = fusionError(entries.imu, entries.cam);
  const mm = (v) => (v === null ? "—" : `${v < 1 ? v.toFixed(3) : v.toFixed(1)} mm`);
  const parts = [];
  if (!layer) parts.push(`<span class="muted">waiting for samples…</span>`);
  else if (!layer.has_imu) parts.push(`<span class="muted">no synchronized IMU for ${PRETTY[fusionLayer] || fusionLayer}: the twin shows the camera alone</span>`);
  else if (!layer.has_camera) parts.push(`<span class="muted">waiting for a camera position</span>`);
  else {
    parts.push(`<span>fused vs camera <b>${mm(fused)}</b> RMS</span>`);
    parts.push(`<span>IMU alone vs camera <b>${mm(imu)}</b> RMS</span>`);
    const bias = layer.bias_estimate_m_s2;
    parts.push(`<span>learnt IMU offset <b>${bias === null ? "—" : `${bias >= 0 ? "+" : ""}${bias.toFixed(4)} m/s²`}</b></span>`);
  }
  el("fusionStats").innerHTML = parts.join("");
}

function wireFusion() {
  const select = el("fusionLayer");
  select.value = fusionLayer;
  select.addEventListener("change", () => {
    fusionLayer = select.value;
    writePrefs({ fusionLayer });
    select.blur();
    drawFusion();
    renderFusionStats(status);
  });
}

function wireAbLayer() {
  const select = el("abLayer");
  select.value = abLayer;
  select.addEventListener("change", () => {
    abLayer = select.value;
    writePrefs({ abLayer });
    renderAbLegends();
    if (abBuf && abBuf.t.length) drawAbChart();
  });
}

function wireRecords() {
  el("createRecordBtn").addEventListener("click", () => togglePop("createPanel"));
  el("loadRecordBtn").addEventListener("click", () => togglePop("loadPanel"));
  for (const button of document.querySelectorAll(".popClose")) {
    button.addEventListener("click", () => closePops(null));
  }
  document.addEventListener("click", (event) => {
    if (!event.target.closest(".recActions")) closePops(null);
  });
  el("createRecord").addEventListener("click", async () => {
    const result = await recordAction("/api/record/create", { name: el("recordName").value.trim() || null },
      "createError");
    if (result) el("recordName").value = "";
  });
  el("recordName").addEventListener("keydown", (event) => {
    if (event.key === "Enter") el("createRecord").click();
  });
  for (const button of document.querySelectorAll(".runBtn")) {
    button.addEventListener("click", async () => {
      const run = button.dataset.run;
      if (recState && recState.recording_run === run) await recordAction("/api/record/run/stop", {}, "createError");
      else await recordAction("/api/record/run/start", { run }, "createError");
    });
  }
  el("closeRecord").addEventListener("click", async () => {
    await recordAction("/api/record/close", {}, "createError");
    closePops(null);
  });
  el("loadActive").addEventListener("click", async () => {
    const id = recState && recState.active && recState.active.id;
    if (!id) return;
    await recordAction("/api/record/close", {}, "createError");
    if (await recordAction("/api/record/load", { id, run: "off" }, "createError")) closePops(null);
  });
  el("recordList").addEventListener("click", async (event) => {
    const load = event.target.closest("[data-load]");
    const resume = event.target.closest("[data-resume]");
    if (load) {
      if (await recordAction("/api/record/load", { id: load.dataset.load, run: load.dataset.run }, "loadError")) {
        closePops(null);
      }
    } else if (resume) {
      if (await recordAction("/api/record/open", { id: resume.dataset.resume }, "loadError")) {
        togglePop("createPanel");
      }
    }
  });
  for (const [id, run] of [["playOff", "off"], ["playOn", "on"]]) {
    el(id).addEventListener("click", (event) => {
      event.currentTarget.blur();
      const loaded = recState && recState.loaded;
      if (loaded && loaded.run !== run) recordAction("/api/record/load", { id: loaded.id, run });
    });
  }
  el("unloadRecord").addEventListener("click", (event) => {
    event.currentTarget.blur();
    recordAction("/api/record/unload", {});
  });
}

initTheme();
if (readPrefs().focus) setFocus(true);
wire();
wireRecords();
wireAbLayer();
wireFusion();
wireLegendToggles();
connect();
refreshMetrics();
renderAbLegends();
setTimeout(fitTwin, 600);      // once the legends below the charts have content
setInterval(refreshMetrics, 2000);
