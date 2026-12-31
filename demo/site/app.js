const $ = (id) => document.getElementById(id);
const NS = "http://www.w3.org/2000/svg";
// Row layout used by the page; unpack() builds it from data.json.
const [T, LOAD, TRUTH, EST, LO, HI, HEAD, STATUS, REASON] = [0, 1, 2, 3, 4, 5, 6, 7, 8];

const expand = (runs) => runs.flatMap(([count, value]) => Array(count).fill(value));
// data.json (demo/export_demo.py) stores temperatures as tenths of a degree C.
function unpack(run) {
  const half = expand(run.half_width), status = expand(run.status), reason = expand(run.reason);
  const total = run.truth.length * run.step_s;
  run.limit /= 10;
  run.rows = run.truth.map((truth, i) => {
    const t = (i + 1) * run.step_s, e = run.estimate[i], known = e !== null;
    const load = run.load[Math.min(Math.floor((t / total) * run.load.length), run.load.length - 1)];
    const hi = known ? (e + half[i]) / 10 : null;
    return [t, load, truth / 10, known ? e / 10 : null, known ? (e - half[i]) / 10 : null, hi, known ? run.limit - hi : null, status[i], reason[i]];
  });
}

const data = await (await fetch("data.json")).json();
for (const each of data.assets) each.cases.forEach(unpack);
let asset = data.assets[0], run = asset.cases[0], at = 0, timer = null, geometry = null;

const deg = (c) => `${c.toFixed(1)} °C`;
const pct = (share) => `${Math.round(share * 100)}%`;

function el(tag, attrs = {}, text) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
}
function draw(svg, tag, attrs, text) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return svg.appendChild(node);
}

function clock(seconds) {
  const total = run.rows.at(-1)[T];
  if (total <= 300) return `${Math.round(seconds)} s`;
  if (total <= 3600) return `${Math.round(seconds / 60)} min`;
  return `${Math.floor(seconds / 3600)} h ${String(Math.round((seconds % 3600) / 60) % 60).padStart(2, "0")}`;
}
function ticks(lo, hi, count) {
  const raw = (hi - lo) / count, power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw);
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(6));
  return out;
}
function timeTicks(total) {
  const step = total <= 300 ? 30 : total <= 1800 ? 300 : total <= 3600 ? 600 : 3600;
  return Array.from({ length: Math.floor(total / step + 1e-6) + 1 }, (_, i) => i * step);
}
// Consecutive rows that have an estimate, so a gap is drawn as a gap.
function stretches(rows, has) {
  const out = [];
  rows.forEach((row, i) => {
    if (!has(row)) return;
    if (i && has(rows[i - 1])) out.at(-1).push(row); else out.push([row]);
  });
  return out;
}
const path = (points) => points.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join("");

function drawCharts() {
  const rows = run.rows, total = rows.at(-1)[T], limit = run.limit;
  const svg = $("chart"), box = svg.getBoundingClientRect();
  const W = box.width, H = box.height, left = 46, right = 12, top = 22, bottom = 26;
  svg.replaceChildren();
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("aria-label", `${asset.label} over time: estimate, 90% range and true value`);
  const values = rows.flatMap((r) => [r[TRUTH], r[LO], r[HI]]).filter((v) => v !== null);
  let lo = Math.min(...values), hi = Math.max(...values);
  const span = Math.max(hi - lo, 4);
  // A limit far above the data would flatten the curves; it is stated instead.
  const onScale = limit < hi + span * 0.6;
  if (onScale) hi = Math.max(hi, limit);
  const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
  const x = (t) => left + (t / total) * (W - left - right);
  const y = (c) => top + ((hi - c) / (hi - lo)) * (H - top - bottom);
  geometry = { left, right, W, total, x, y, top, H, bottom };

  for (const gap of stretches(rows, (r) => r[EST] === null))
    draw(svg, "rect", { class: "gap", x: x(gap[0][T]), y: top, width: x(gap.at(-1)[T]) - x(gap[0][T]), height: H - top - bottom });
  for (const v of ticks(lo, hi, 5)) {
    draw(svg, "line", { class: "g", x1: left, x2: W - right, y1: y(v), y2: y(v) });
    draw(svg, "text", { x: left - 8, y: y(v) + 4, "text-anchor": "end" }, `${v}`);
  }
  const tt = timeTicks(total), every = Math.ceil(tt.length / Math.max(2, Math.floor(W / 80)));
  tt.forEach((t, i) => {
    if (i % every) return;
    const anchor = i === 0 ? "start" : x(t) > W - 30 ? "end" : "middle";
    draw(svg, "text", { x: x(t), y: H - 7, "text-anchor": anchor }, total > 3600 ? `${t / 3600} h` : clock(t));
  });
  for (const part of stretches(rows, (r) => r[EST] !== null)) {
    const upper = part.map((r) => [x(r[T]), y(r[HI])]);
    const lower = part.map((r) => [x(r[T]), y(r[LO])]).reverse();
    draw(svg, "path", { class: "band", d: `${path([...upper, ...lower])}Z` });
    draw(svg, "path", { class: "est", d: path(part.map((r) => [x(r[T]), y(r[EST])])) });
  }
  draw(svg, "path", { class: "truth", d: path(rows.map((r) => [x(r[T]), y(r[TRUTH])])) });
  if (onScale) draw(svg, "line", { class: "limit", x1: left, x2: W - right, y1: y(limit), y2: y(limit) });
  draw(svg, "text", { class: "big", x: W - right, y: onScale ? y(limit) - 6 : 14, "text-anchor": "end" },
    onScale ? `Limit ${limit.toFixed(0)} °C` : `Limit is ${limit.toFixed(0)} °C, above this view`);
  for (const gap of stretches(rows, (r) => r[EST] === null))
    draw(svg, "text", { class: "big", x: (x(gap[0][T]) + x(gap.at(-1)[T])) / 2, y: H - bottom - 12, "text-anchor": "middle" }, "No estimate");
  $("l-limit").hidden = !onScale;

  const small = $("load"), h = small.getBoundingClientRect().height;
  small.replaceChildren();
  small.setAttribute("viewBox", `0 0 ${W} ${h}`);
  small.setAttribute("aria-label", `${asset.load_label} over time`);
  const loads = rows.map((r) => r[LOAD]);
  const min = Math.min(0, ...loads), max = Math.max(...loads);
  const ly = (v) => 10 + ((max - v) / (max - min)) * (h - 20);
  for (const v of ticks(min, max, min < 0 ? 4 : 2)) {
    draw(small, "line", { class: v === 0 ? "ax" : "g", x1: left, x2: W - right, y1: ly(v), y2: ly(v) });
    draw(small, "text", { x: left - 8, y: ly(v) + 4, "text-anchor": "end" }, `${v}`);
  }
  const steps = [];
  rows.forEach((r, i) => { if (i) steps.push([x(r[T]), ly(rows[i - 1][LOAD])]); steps.push([x(r[T]), ly(r[LOAD])]); });
  draw(small, "path", { class: "loadline", d: path(steps) });
  geometry.cursor = draw(svg, "line", { class: "cur", y1: top, y2: H - bottom });
  geometry.cursor2 = draw(small, "line", { class: "cur", y1: 4, y2: h - 4 });
  geometry.point = draw(svg, "circle", { class: "pt", r: 5 });
}

function readout() {
  const row = run.rows[at], known = row[EST] !== null, g = geometry, X = g.x(row[T]);
  for (const line of [g.cursor, g.cursor2]) { line.setAttribute("x1", X); line.setAttribute("x2", X); }
  g.point.setAttribute("cx", X);
  g.point.setAttribute("cy", known ? g.y(row[EST]) : 0);
  g.point.style.display = known ? "" : "none";
  $("time").value = at;
  $("time").setAttribute("aria-valuetext", clock(row[T]));
  $("clock").textContent = clock(row[T]);
  $("f-value").textContent = known ? deg(row[EST]) : "No estimate";
  $("f-range").textContent = known ? `90% range ${row[LO].toFixed(1)} to ${deg(row[HI])}` : "";
  $("f-head").textContent = !known ? "Not available" : row[HEAD] > 0 ? `${row[HEAD].toFixed(1)} °C` : `${(-row[HEAD]).toFixed(1)} °C over`;
  $("f-limit").textContent = `Limit ${run.limit.toFixed(0)} °C, measured from the hot end of the range`;
  $("f-truth").textContent = deg(row[TRUTH]);
  $("f-inside").textContent = !known ? "The twin never sees this" : row[TRUTH] >= row[LO] && row[TRUTH] <= row[HI] ? "Inside the 90% range" : "Outside the 90% range";
  const status = $("f-status");
  status.replaceChildren(el("span", { class: `dot ${row[STATUS]}` }),
    { ok: "Below limit", breached: "Over limit", unavailable: "Withheld" }[row[STATUS]] ?? row[STATUS]);
  $("f-reason").textContent = row[REASON];
}

function stop() { clearInterval(timer); timer = null; $("play").textContent = "Play"; }
function play() {
  if (timer) return stop();
  if (at >= run.rows.length - 1) at = 0;
  $("play").textContent = "Pause";
  timer = setInterval(() => { at += 1; readout(); if (at >= run.rows.length - 1) stop(); }, 60);
}

function show(nextAsset, nextRun) {
  stop();
  asset = nextAsset; run = nextRun;
  at = Math.round(run.rows.length / 2);
  for (const b of $("assets").querySelectorAll("button")) b.setAttribute("aria-current", b.dataset.id === asset.id);
  $("title").textContent = asset.title;
  $("note").textContent = run.note;
  $("sensors").textContent = `The twin receives load, ${asset.sensors}`;
  $("cases").replaceChildren(...asset.cases.map((c) => {
    const b = el("button", { type: "button", "aria-pressed": c === run }, c.title);
    b.onclick = () => { show(asset, c); $("cases").querySelector("[aria-pressed=true]").focus(); };
    return b;
  }));
  $("f-label").textContent = `${asset.label}, estimated`;
  $("c-title").textContent = `${asset.label} (°C)`;
  $("l-title").textContent = `${asset.load_label} (${asset.load_unit})`;
  $("time").max = run.rows.length - 1;
  const good = run.inside_range >= 0.85;
  $("score").textContent = `In this run the true value was inside the 90% range ${pct(run.inside_range)} of the time the twin gave a number. ` +
    (good ? "" : "It should be about 90%, so this range cannot be relied on yet.");
  const head = el("tr");
  for (const h of ["Time", `${asset.load_label} (${asset.load_unit})`, "Estimate (°C)", "Low (°C)", "High (°C)", "True (°C)", "To limit (°C)"]) head.append(el("th", { scope: "col" }, h));
  const body = run.rows.filter((_, i) => i % 3 === 2).map((r) => {
    const tr = el("tr");
    const c = (v) => (v === null ? "none" : v.toFixed(1));
    for (const v of [clock(r[T]), +r[LOAD].toFixed(2), c(r[EST]), c(r[LO]), c(r[HI]), c(r[TRUTH]), r[HEAD] === null ? "none" : r[HEAD].toFixed(1)]) tr.append(el("td", {}, v));
    return tr;
  });
  $("table").replaceChildren(head, ...body);
  history.replaceState(null, "", `#${asset.id}/${run.id}`);
  drawCharts(); readout();
}

function buildNav() {
  for (const product of [...new Set(data.assets.map((a) => a.product))]) {
    const group = el("div"), list = el("ul");
    group.append(el("h2", {}, product), list);
    for (const a of data.assets.filter((r) => r.product === product)) {
      const b = el("button", { type: "button", "data-id": a.id }, a.title);
      b.append(el("small", {}, a.label));
      b.onclick = () => show(a, a.cases[0]);
      const li = el("li"); li.append(b); list.append(li);
    }
    $("assets").append(group);
  }
  $("assets").append(el("p", {}, "UptimeTwin's motor and chiller models exist but are not connected to the hidden test yet, so they are not shown."));
}

function buildTests() {
  const h = data.holdout;
  $("test-note").textContent = h.note;
  const head = el("tr");
  for (const t of ["Model", "Measure", "Target", "Typical run", "Worst 10% of runs", "Result"]) head.append(el("th", { scope: "col" }, t));
  $("tests").replaceChildren(head, ...h.rows.map((r) => {
    const tr = el("tr");
    r.forEach((v, i) => tr.append(el("td", i === 5 && v !== "Pass" ? { class: "miss" } : {}, v)));
    return tr;
  }));
}

function scrub(event) {
  const box = event.currentTarget.getBoundingClientRect(), g = geometry;
  const t = ((event.clientX - box.left - g.left) / (g.W - g.left - g.right)) * g.total;
  stop();
  at = Math.max(0, Math.min(run.rows.length - 1, Math.round((t / g.total) * (run.rows.length - 1))));
  readout();
}
for (const id of ["chart", "load"]) { $(id).addEventListener("pointermove", scrub); $(id).addEventListener("pointerdown", scrub); }
$("time").oninput = (e) => { stop(); at = +e.target.value; readout(); };
$("play").onclick = play;
new ResizeObserver(() => { drawCharts(); readout(); }).observe($("view"));

buildNav(); buildTests();
const [a, c] = location.hash.slice(1).split("/");
const first = data.assets.find((r) => r.id === a) ?? data.assets.find((r) => r.id === "transformer");
show(first, first.cases.find((r) => r.id === c) ?? first.cases[0]);
