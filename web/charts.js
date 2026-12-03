// Small SVG chart helpers (no dependencies). Colours come from CSS custom properties (light/dark),
// categorical slots in fixed order, diverging blue <-> red with a grey midpoint. One y-axis per chart.

const NS = "http://www.w3.org/2000/svg";
const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
export const slot = i => css(`--s${(i % 8) + 1}`);

function el(tag, attrs = {}, parent) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}

function niceTicks(lo, hi, n = 5) {
  if (!isFinite(lo) || !isFinite(hi)) return [0];
  if (lo === hi) { lo -= 1; hi += 1; }
  const span = hi - lo, step0 = span / n, mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => span / s <= n) || 10 * mag;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-12; v += step) out.push(Math.abs(v) < 1e-12 ? 0 : v);
  return out;
}

export function fmt(v, f = ".2f") {
  if (v === null || v === undefined || !isFinite(v)) return "n/a";
  const m = f.match(/^([+]?)\.(\d)([f%])$/);
  if (!m) return String(v);
  const [, plus, d, kind] = m;
  const s = kind === "%" ? (v * 100).toFixed(+d) + "%" : v.toFixed(+d);
  return plus && v > 0 ? "+" + s : s;
}

function frame(container, { title, height = 320, legend = [] }) {
  container.innerHTML = "";
  container.classList.add("chart");
  if (title) { const h = document.createElement("div"); h.className = "chart-title"; h.textContent = title; container.appendChild(h); }
  if (legend.length > 1) {
    const lg = document.createElement("div"); lg.className = "legend";
    legend.forEach(({ name, color }) => { const s = document.createElement("span"); s.innerHTML = `<i style="background:${color}"></i>${name}`; lg.appendChild(s); });
    container.appendChild(lg);
  }
  const wrap = document.createElement("div"); wrap.className = "plot"; container.appendChild(wrap);
  const width = Math.max(280, wrap.clientWidth || container.clientWidth || 600);
  const svg = el("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": title || "chart" }, wrap);
  const tip = document.createElement("div"); tip.className = "tip"; wrap.appendChild(tip);
  return { svg, width, height, tip, wrap };
}

function showTip(tip, wrap, html, x, y) {
  tip.innerHTML = html; tip.style.display = "block";
  const w = tip.offsetWidth, W = wrap.clientWidth;
  tip.style.left = Math.min(Math.max(4, x + 12), W - w - 4) + "px";
  tip.style.top = Math.max(0, y - 36) + "px";
}

function axisText(svg, x, y, text, anchor = "middle", cls = "ax") { const t = el("text", { x, y, "text-anchor": anchor, class: cls }, svg); t.textContent = text; return t; }

// horizontal bars (one series), optional symmetric error bars, zero line
export function barH(container, { labels, values, errors = null, title, xLabel = "", f = ".2f", color = 0 }) {
  const rowH = 24, padL = Math.min(220, 12 + 7 * Math.max(...labels.map(l => String(l).length), 4));
  const height = Math.max(140, rowH * labels.length + 56);
  const { svg, width, tip, wrap } = frame(container, { title, height });
  const lo = Math.min(0, ...values.map((v, i) => v - (errors ? errors[i] : 0)));
  const hi = Math.max(0, ...values.map((v, i) => v + (errors ? errors[i] : 0)));
  const pad = (hi - lo) * 0.06 || 1;
  const x0 = padL, x1 = width - 16, sx = v => x0 + (v - (lo - pad)) / (hi + pad - (lo - pad)) * (x1 - x0);
  const ticks = niceTicks(lo - pad, hi + pad, 5);
  for (const t of ticks) { el("line", { x1: sx(t), x2: sx(t), y1: 8, y2: height - 34, class: "grid" }, svg); axisText(svg, sx(t), height - 20, fmt(t, f)); }
  el("line", { x1: sx(0), x2: sx(0), y1: 8, y2: height - 34, class: "axis" }, svg);
  if (xLabel) axisText(svg, (x0 + x1) / 2, height - 4, xLabel, "middle", "ax lab");
  labels.forEach((lab, i) => {
    const y = 12 + i * rowH, v = values[i];
    axisText(svg, padL - 8, y + 12, lab, "end", "ax cat");
    const a = sx(Math.min(0, v)), b = sx(Math.max(0, v));
    const r = el("rect", { x: a, y: y + 3, width: Math.max(1, b - a), height: rowH - 8, rx: 3, fill: slot(color) }, svg);
    if (errors) { const e = errors[i]; el("line", { x1: sx(v - e), x2: sx(v + e), y1: y + rowH / 2 - 1, y2: y + rowH / 2 - 1, class: "err" }, svg); }
    const hit = el("rect", { x: x0, y, width: x1 - x0, height: rowH, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", ev => showTip(tip, wrap, `<b>${lab}</b><br>${fmt(v, f)}${errors ? ` &plusmn; ${fmt(errors[i], f)}` : ""}`, ev.offsetX, ev.offsetY));
    hit.addEventListener("mouseleave", () => (tip.style.display = "none"));
    r.setAttribute("pointer-events", "none");
  });
}

// grouped vertical bars: categories on x, series in fixed slot order
export function bars(container, { categories, series, title, yLabel = "", f = ".2f", height = 300, ref = null }) {
  const { svg, width, tip, wrap } = frame(container, { title, height, legend: series.map((s, i) => ({ name: s.name, color: slot(s.slot ?? i) })) });
  const all = series.flatMap(s => s.values).filter(v => isFinite(v));
  const lo = Math.min(0, ...all), hi = Math.max(0, ...all, ref ?? -Infinity);
  const padB = 48, padL = 48, y0 = height - padB, y1 = 10;
  const sy = v => y0 - (v - lo) / ((hi - lo) || 1) * (y0 - y1);
  const ticks = niceTicks(lo, hi, 5);
  for (const t of ticks) { el("line", { x1: padL, x2: width - 8, y1: sy(t), y2: sy(t), class: "grid" }, svg); axisText(svg, padL - 6, sy(t) + 4, fmt(t, f), "end"); }
  el("line", { x1: padL, x2: width - 8, y1: sy(0), y2: sy(0), class: "axis" }, svg);
  if (ref !== null) { el("line", { x1: padL, x2: width - 8, y1: sy(ref), y2: sy(ref), class: "ref" }, svg); }
  if (yLabel) { const t = axisText(svg, 12, (y0 + y1) / 2, yLabel, "middle", "ax lab"); t.setAttribute("transform", `rotate(-90 12 ${(y0 + y1) / 2})`); }
  const cw = (width - padL - 8) / categories.length, bw = Math.min(28, Math.max(3, (cw - 8) / series.length - 2));
  const gw = series.length * bw + (series.length - 1) * 2;
  categories.forEach((c, i) => {
    const cx = padL + i * cw;
    series.forEach((s, j) => {
      const v = s.values[i]; if (!isFinite(v)) return;
      const x = cx + (cw - gw) / 2 + j * (bw + 2), a = sy(Math.max(0, v)), b = sy(Math.min(0, v));
      el("rect", { x, y: a, width: bw, height: Math.max(1, b - a), rx: 3, fill: slot(s.slot ?? j) }, svg);
    });
    const lab = axisText(svg, cx + cw / 2, y0 + 16, String(c), "middle", "ax cat");
    if (categories.length > 8) { lab.setAttribute("transform", `rotate(-35 ${cx + cw / 2} ${y0 + 16})`); lab.setAttribute("text-anchor", "end"); }
    const hit = el("rect", { x: cx, y: y1, width: cw, height: y0 - y1, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", ev => showTip(tip, wrap, `<b>${c}</b><br>` + series.map(s => `${s.name}: ${fmt(s.values[i], f)}`).join("<br>"), ev.offsetX, ev.offsetY));
    hit.addEventListener("mouseleave", () => (tip.style.display = "none"));
  });
}

// line chart with crosshair tooltip; x = array of labels (dates or numbers)
export function lines(container, { x, series, title, yLabel = "", f = ".2f", height = 300, refs = [], logY = false, xFmt = v => v }) {
  const { svg, width, tip, wrap } = frame(container, { title, height, legend: series.map((s, i) => ({ name: s.name, color: slot(s.slot ?? i) })) });
  const tr = v => (logY ? Math.log10(v) : v);
  const all = series.flatMap(s => s.values).filter(v => isFinite(v) && (!logY || v > 0)).map(tr);
  refs.forEach(r => all.push(tr(r.y)));
  let lo = Math.min(...all), hi = Math.max(...all); const pad = (hi - lo) * 0.06 || 0.5; lo -= pad; hi += pad;
  const padL = 52, padB = 30, y0 = height - padB, y1 = 10, x0 = padL, x1 = width - 12;
  const n = x.length, sx = i => x0 + (n > 1 ? i / (n - 1) : 0.5) * (x1 - x0), sy = v => y0 - (tr(v) - lo) / (hi - lo) * (y0 - y1);
  if (logY) {
    const vals = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200].filter(v => Math.log10(v) >= lo && Math.log10(v) <= hi);
    for (const t of vals) { el("line", { x1: x0, x2: x1, y1: sy(t), y2: sy(t), class: "grid" }, svg); axisText(svg, x0 - 6, sy(t) + 4, String(t), "end"); }
  } else {
    for (const t of niceTicks(lo, hi, 5)) { el("line", { x1: x0, x2: x1, y1: y0 - (t - lo) / (hi - lo) * (y0 - y1), y2: y0 - (t - lo) / (hi - lo) * (y0 - y1), class: "grid" }, svg); axisText(svg, x0 - 6, y0 - (t - lo) / (hi - lo) * (y0 - y1) + 4, fmt(t, f), "end"); }
  }
  const nt = Math.min(6, n); for (let i = 0; i < nt; i++) { const j = Math.round(i * (n - 1) / Math.max(1, nt - 1)); axisText(svg, sx(j), height - 10, String(xFmt(x[j])), i === 0 ? "start" : i === nt - 1 ? "end" : "middle"); }
  if (yLabel) { const t = axisText(svg, 12, (y0 + y1) / 2, yLabel, "middle", "ax lab"); t.setAttribute("transform", `rotate(-90 12 ${(y0 + y1) / 2})`); }
  refs.forEach(r => { el("line", { x1: x0, x2: x1, y1: sy(r.y), y2: sy(r.y), class: "ref" }, svg); if (r.label) axisText(svg, x1 - 4, sy(r.y) - 5, r.label, "end", "ax reflab"); });
  series.forEach((s, j) => {
    let d = "", pen = false;
    s.values.forEach((v, i) => { if (!isFinite(v) || (logY && v <= 0)) { pen = false; return; } d += (pen ? "L" : "M") + sx(i).toFixed(1) + "," + sy(v).toFixed(1); pen = true; });
    el("path", { d, fill: "none", stroke: slot(s.slot ?? j), "stroke-width": 2, "stroke-linejoin": "round" }, svg);
    if (s.markers) s.values.forEach((v, i) => { if (isFinite(v)) el("circle", { cx: sx(i), cy: sy(v), r: 3, fill: slot(s.slot ?? j) }, svg); });
  });
  const cross = el("line", { x1: 0, x2: 0, y1: y1, y2: y0, class: "cross", visibility: "hidden" }, svg);
  const hit = el("rect", { x: x0, y: y1, width: x1 - x0, height: y0 - y1, fill: "transparent" }, svg);
  hit.addEventListener("mousemove", ev => {
    const i = Math.max(0, Math.min(n - 1, Math.round((ev.offsetX - x0) / (x1 - x0) * (n - 1))));
    cross.setAttribute("x1", sx(i)); cross.setAttribute("x2", sx(i)); cross.setAttribute("visibility", "visible");
    showTip(tip, wrap, `<b>${xFmt(x[i])}</b><br>` + series.map((s, j) => `<i class="dot" style="background:${slot(s.slot ?? j)}"></i>${s.name}: ${fmt(s.values[i], f)}`).join("<br>"), ev.offsetX, ev.offsetY);
  });
  hit.addEventListener("mouseleave", () => { tip.style.display = "none"; cross.setAttribute("visibility", "hidden"); });
}

function divColor(v, zmax) {
  const t = Math.max(-1, Math.min(1, v / zmax));
  const stops = [css("--div-neg2"), css("--div-neg1"), css("--div-mid"), css("--div-pos1"), css("--div-pos2")];
  const pos = (t + 1) * 2, i = Math.min(3, Math.floor(pos)), f = pos - i;
  const a = hex(stops[i]), b = hex(stops[i + 1]);
  return `rgb(${a.map((c, k) => Math.round(c + (b[k] - c) * f)).join(",")})`;
}
function hex(h) { h = h.replace("#", ""); return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16)); }

export function heatmap(container, { rows, cols, z, title, zmax = null, f = ".2f", cell = null }) {
  const padL = Math.min(210, 12 + 6.6 * Math.max(...rows.map(r => String(r).length), 3)), padT = 8, padB = 46;
  const cw0 = cell || Math.max(10, Math.min(46, ((container.clientWidth || 700) - padL - 70) / cols.length));
  const ch = Math.max(9, Math.min(22, cw0));
  const height = padT + rows.length * ch + padB;
  const { svg, width, tip, wrap } = frame(container, { title, height });
  const zm = zmax ?? Math.max(1e-12, ...z.flat().map(v => Math.abs(v)).filter(isFinite));
  const cw = Math.min(cw0, (width - padL - 70) / cols.length);
  rows.forEach((r, i) => {
    if (ch >= 9) axisText(svg, padL - 6, padT + i * ch + ch * 0.72, String(r), "end", "ax cat small");
    cols.forEach((c, j) => {
      const v = z[i][j];
      const rect = el("rect", { x: padL + j * cw, y: padT + i * ch, width: cw - 1, height: ch - 1, fill: isFinite(v) ? divColor(v, zm) : "transparent" }, svg);
      rect.addEventListener("mousemove", ev => showTip(tip, wrap, `<b>${r}</b> / ${c}<br>${fmt(v, f)}`, ev.offsetX, ev.offsetY));
      rect.addEventListener("mouseleave", () => (tip.style.display = "none"));
    });
  });
  cols.forEach((c, j) => { const t = axisText(svg, padL + j * cw + cw / 2, padT + rows.length * ch + 12, String(c), cols.length > 12 ? "end" : "middle", "ax cat small"); if (cols.length > 12) t.setAttribute("transform", `rotate(-50 ${padL + j * cw + cw / 2} ${padT + rows.length * ch + 12})`); });
  const lx = padL + cols.length * cw + 18, ly = padT, lh = Math.min(160, rows.length * ch);
  for (let k = 0; k <= 20; k++) el("rect", { x: lx, y: ly + k * lh / 21, width: 10, height: lh / 21 + 0.5, fill: divColor(zm * (1 - k / 10), zm) }, svg);
  axisText(svg, lx + 14, ly + 8, fmt(zm, f), "start", "ax small"); axisText(svg, lx + 14, ly + lh / 2 + 4, "0", "start", "ax small"); axisText(svg, lx + 14, ly + lh, fmt(-zm, f), "start", "ax small");
}

export function table(container, { columns, rows, caption = "", open = false, formats = {} }) {
  const d = document.createElement("details"); if (open) d.open = true;
  const s = document.createElement("summary"); s.textContent = caption || "Table view"; d.appendChild(s);
  const t = document.createElement("table");
  t.innerHTML = "<thead><tr>" + columns.map(c => `<th>${c}</th>`).join("") + "</tr></thead><tbody>" +
    rows.map(r => "<tr>" + columns.map((c, j) => { const v = r[j]; const f = formats[c]; return `<td class="${typeof v === "number" ? "num" : ""}">${typeof v === "number" ? fmt(v, f || ".3f") : (v ?? "")}</td>`; }).join("") + "</tr>").join("") + "</tbody>";
  d.appendChild(t); container.appendChild(d);
}
