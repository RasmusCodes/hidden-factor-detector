// Hidden Factor Detector - web terminal. Everything is computed in the browser with engine.js.
import * as E from "./engine.js?v=1";
import * as C from "./charts.js?v=1";
import { BUNDLE } from "./data/bundle.js?v=1";

const $ = s => document.querySelector(s);
const TABS = [["portfolio", "Portfolio"], ["exposures", "Exposures"], ["stats", "Statistical factors"], ["corr", "Correlations"],
  ["hidden", "Hidden factors"], ["dynamics", "Dynamics"], ["shocks", "Shock simulator"], ["research", "Research"], ["data", "Data"]];
const META = BUNDLE.meta;
const RANGE = `${META.start} .. ${META.end}`;
const FINFO = Object.fromEntries(META.factorInfo.map(f => [f.code, f]));
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const embed = new URLSearchParams(location.search).get("embed") === "1";
const state = { data: null, start: null, end: null, k: 5, factors: [], tab: new URLSearchParams(location.search).get("tab") || "portfolio", window: 252, rotation: "none", pa: true, comp: 0, episode: 0, pcShock: { comp: 0, size: -3 }, shocks: {} };
const memo = new Map();
const cached = (key, fn) => { if (!memo.has(key)) memo.set(key, fn()); return memo.get(key); };

// ---------------------------------------------------------------------------------------------
// data
// ---------------------------------------------------------------------------------------------

function sampleData() {
  const q = v => v / 1e6;
  return {
    label: "Sample: Ken French 49 industry portfolios (value-weighted, daily)",
    dates: BUNDLE.dates, assets: BUNDLE.assets, groups: BUNDLE.groups,
    X: BUNDLE.returns.map(r => Float64Array.from(r, q)),
    F: BUNDLE.factors.values.map(r => Float64Array.from(r, q)), rf: BUNDLE.factors.rf.map(q),
    factorNames: BUNDLE.factors.names, factorLabels: BUNDLE.factors.labels, defaultFactors: META.defaultFactors,
    hold: Object.fromEntries(BUNDLE.holdings.map(h => [h.asset, h.weight])), messages: [],
  };
}

function uploadData(retText, holdText, groupText) {
  const R = E.readReturns(retText);
  const H = holdText ? E.readHoldings(holdText) : { holdings: R.assets.map(a => ({ asset: a, weight: 1 / R.assets.length, group: "" })), messages: ["no holdings file: equal weights"] };
  const msgs = [...R.messages, ...H.messages];
  // keep assets with at least 98% of returns, then complete rows
  const keep = R.assets.map((a, j) => R.M.filter(r => isFinite(r[j])).length >= 0.98 * R.M.length);
  const assets = R.assets.filter((a, j) => keep[j]);
  if (assets.length < R.assets.length) msgs.push(`dropped ${R.assets.length - assets.length} assets with more than 2% missing returns`);
  const rows = [], dates = [];
  R.M.forEach((r, t) => { const v = r.filter((x, j) => keep[j]); if (v.every(isFinite)) { rows.push(Float64Array.from(v)); dates.push(R.dates[t]); } });
  if (rows.length < 30 || assets.length < 3) throw new Error("need at least 3 assets and 30 complete dates");
  const gmap = {};
  for (const h of H.holdings) if (h.group) gmap[h.asset] = h.group;
  if (groupText) { const g = E.parseCSV(groupText); for (const r of g.rows) gmap[r[0]] = r[1]; }
  const hold = {};
  for (const h of H.holdings) { if (assets.includes(h.asset)) hold[h.asset] = (hold[h.asset] || 0) + h.weight; else msgs.push(`holding ${h.asset} has no return series (dropped)`); }
  // factors: align by date with the bundle's daily factor library
  const idx = new Map(BUNDLE.dates.map((d, i) => [d, i]));
  const common = dates.map(d => idx.get(d)).filter(i => i !== undefined);
  let F = null, rf = null, X = rows, dd = dates;
  if (common.length >= 0.9 * dates.length && common.length >= 60) {
    const sel = dates.map((d, t) => [t, idx.get(d)]).filter(p => p[1] !== undefined);
    X = sel.map(p => rows[p[0]]); dd = sel.map(p => dates[p[0]]);
    F = sel.map(p => Float64Array.from(BUNDLE.factors.values[p[1]], v => v / 1e6));
    rf = sel.map(p => BUNDLE.factors.rf[p[1]] / 1e6);
  } else msgs.push(`dates do not match the daily factor library (${RANGE}): identified-factor tabs are off`);
  return { label: "Your files", dates: dd, assets, groups: assets.map(a => gmap[a] || "Other"), X, F, rf: rf || dd.map(() => 0),
    factorNames: BUNDLE.factors.names, factorLabels: BUNDLE.factors.labels, defaultFactors: META.defaultFactors, hold, messages: msgs };
}

function view() {
  const d = state.data;
  const i0 = state.start, i1 = state.end + 1;
  const X = d.X.slice(i0, i1), F = d.F ? d.F.slice(i0, i1) : null, rf = d.rf.slice(i0, i1), dates = d.dates.slice(i0, i1);
  const tot = Object.values(d.hold).reduce((a, b) => a + b, 0) || 1;
  const w = Float64Array.from(d.assets, a => (d.hold[a] || 0) / tot);
  const fidx = state.factors.map(f => d.factorNames.indexOf(f)).filter(i => i >= 0);
  const Fs = F ? F.map(r => Float64Array.from(fidx, i => r[i])) : null;
  const rp = X.map(r => E.dot(r, w));
  const key = `${d.label}|${i0}|${i1}|${state.factors.join(",")}|${Array.from(w).map(v => v.toFixed(6)).join(",")}`;
  return { ...d, X, F, Fs, rf, dates, w, rp, fnames: fidx.map(i => d.factorNames[i]), key, T: X.length, N: X[0].length };
}

// ---------------------------------------------------------------------------------------------
// helpers
// ---------------------------------------------------------------------------------------------

const ann = 252;
const pct = (v, d = 1) => C.fmt(v, `.${d}%`);
function tiles(container, items) { const div = document.createElement("div"); div.className = "tiles"; div.innerHTML = items.map(([l, v]) => `<div class="tile"><div class="l">${l}</div><div class="v">${v}</div></div>`).join(""); container.appendChild(div); }
function block(container, cls = "") { const d = document.createElement("div"); if (cls) d.className = cls; container.appendChild(d); return d; }
function heading(container, text, level = "h2") { const h = document.createElement(level); h.textContent = text; container.appendChild(h); }
function para(container, html, cls = "note") { const p = document.createElement("p"); p.className = cls; p.innerHTML = html; container.appendChild(p); return p; }
function maxDrawdown(r) { let v = 1, peak = 1, mdd = 0; for (const x of r) { v *= 1 + x; peak = Math.max(peak, v); mdd = Math.min(mdd, v / peak - 1); } return mdd; }
function stdev(a) { const m = a.reduce((x, y) => x + y, 0) / a.length; return Math.sqrt(a.reduce((x, y) => x + (y - m) ** 2, 0) / (a.length - 1)); }
function corr(a, b) { const n = a.length; let ma = 0, mb = 0; for (let i = 0; i < n; i++) { ma += a[i]; mb += b[i]; } ma /= n; mb /= n; let sab = 0, saa = 0, sbb = 0; for (let i = 0; i < n; i++) { sab += (a[i] - ma) * (b[i] - mb); saa += (a[i] - ma) ** 2; sbb += (b[i] - mb) ** 2; } return sab / Math.sqrt(saa * sbb); }

function exposuresCalc(v) {
  return cached("exp|" + v.key, () => {
    const y = v.rp.map((x, t) => x - v.rf[t]);
    const reg = E.ols(y, v.Fs, { hacLags: 5 });
    const hidx = v.assets.map((a, i) => i).filter(i => v.w[i] !== 0);
    const B = [], d = [];
    for (const i of hidx) { const yi = v.X.map((r, t) => r[i] - v.rf[t]); const o = E.ols(yi, v.Fs); B.push(o.params.slice(1)); d.push(o.resid.reduce((a, e) => a + e * e, 0) / (o.n - o.p)); }
    const Omega = E.covariance(v.Fs);
    const wh = hidx.map(i => v.w[i]);
    const fr = E.factorRisk(wh, B, Omega, d);
    // asset risk contributions w_i (Sigma w)_i with Sigma = B Omega B' + D
    const Bw = new Float64Array(v.fnames.length); hidx.forEach((i, r) => B[r].forEach((b, k) => (Bw[k] += b * wh[r])));
    const OBw = E.matvec(Omega, Bw);
    const contrib = hidx.map((i, r) => wh[r] * (B[r].reduce((a, b, k) => a + b * OBw[k], 0) + d[r] * wh[r]));
    return { y, reg, B, d, hidx, fr, contrib };
  });
}

// monthly regression of the portfolio's excess return on the market and electricity-demand news (EIA-861M)
function elecCalc(v) {
  return cached("elec|" + v.key, () => {
    const el = BUNDLE.electricity;
    const news = new Map(el.months.map((m, i) => [m, el.news[i]]));
    const mt = v.F.map((r, t) => r[0] + v.rf[t]);
    const M = E.monthlyCompound(v.dates, [v.rp, v.rf, mt], el.minDays);
    const y = [], X = [], used = [];
    M.months.forEach((m, i) => {
      const nv = news.get(m);
      if (nv === null || nv === undefined) return;
      y.push(M.values[0][i] - M.values[1][i]); X.push(Float64Array.from([M.values[2][i] - M.values[1][i], nv / 1e6])); used.push(m);
    });
    return { used, reg: y.length >= 24 ? E.ols(y, X, { hacLags: el.hacLags }) : null };
  });
}

function renderElectricity(p, v) {
  const el = BUNDLE.electricity;
  heading(p, "Electricity demand (monthly macro proxy, EIA-861M)", "h3");
  const ex = elecCalc(v);
  if (!ex.reg) para(p, `Needs at least 24 calendar months with ${el.minDays} or more trading days inside the selected period and inside the EIA data (to ${el.end}).`);
  else {
    const r = ex.reg;
    tiles(p, [["Beta on demand news", `${C.fmt(r.params[2], "+.2f")} (t ${r.t[2].toFixed(1)})`], ["Market beta (monthly)", r.params[1].toFixed(2)],
      ["R-squared", r.r2.toFixed(2)], [`Months, ${ex.used[0]} .. ${ex.used[ex.used.length - 1]}`, String(r.n)]]);
  }
  const m0 = v.dates[0].slice(0, 7), m1 = v.dates[v.T - 1].slice(0, 7);
  const ix = el.months.map((m, i) => i).filter(i => el.months[i] >= m0 && el.months[i] <= m1 && el.yoy[i] !== null);
  if (ix.length > 1) C.lines(block(p), { x: ix.map(i => el.months[i]), series: [{ name: "12-month log growth of US retail electricity sales (%)", values: ix.map(i => el.yoy[i] / 1e4) }], title: "US retail electricity sales, growth over 12 months (%)", f: ".1f", refs: [{ y: 0 }] });
  para(p, `Source: EIA-861M, monthly retail sales of electricity, all sectors, 50 states and DC (public domain), data to ${el.end}. Demand news = the monthly change in the 12-month growth rate. The regression is contemporaneous: the portfolio's monthly excess return on the market and on the news (calendar months with ${el.minDays} or more trading days, Newey-West with ${el.hacLags} lags). EIA publishes each month about two months later, so this measures co-movement, not a tradeable signal. A beta of +1 means that a month in which demand growth rose by 1 percentage point came with a 1% higher return. No equity stand-in for electricity demand passed the proxy test (see the Data tab).`);
}

function identify(scores, Fs, fnames) {
  const T = scores.length;
  const Fz = (() => { const mu = E.colMeans(Fs); const sd = mu.map((m, k) => Math.sqrt(Fs.reduce((a, r) => a + (r[k] - m) ** 2, 0) / (T - 1))); return Fs.map(r => Float64Array.from(r, (x, k) => (x - mu[k]) / sd[k])); })();
  const rows = [];
  for (let j = 0; j < scores[0].length; j++) {
    const s = scores.map(r => r[j]);
    const m = s.reduce((a, b) => a + b, 0) / T, sd = stdev(s);
    const sz = s.map(x => (x - m) / sd);
    const o = E.ols(sz, Fz);
    const coefs = o.params.slice(1).map((c, k) => [fnames[k], c]).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
    const cs = fnames.map((f, k) => corr(s, Fs.map(r => r[k])));
    let bi = 0; cs.forEach((c, k) => { if (Math.abs(c) > Math.abs(cs[bi])) bi = k; });
    rows.push({ r2: o.r2, label: o.r2 >= 0.5 ? "identified" : o.r2 >= 0.2 ? "partly identified" : "latent", drivers: coefs.slice(0, 3).map(([f, c]) => `${f} ${c >= 0 ? "+" : ""}${c.toFixed(2)}`).join(", "), best: fnames[bi], bestCorr: cs[bi] });
  }
  return rows;
}

function parallelAnalysis(X, nperm = 10, q = 0.95, seed = 7) {
  let s = seed >>> 0; const rnd = () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
  const T = X.length, N = X[0].length, perms = [];
  for (let p = 0; p < nperm; p++) {
    const cols = [];
    for (let j = 0; j < N; j++) { const c = X.map(r => r[j]); for (let i = T - 1; i > 0; i--) { const k = Math.floor(rnd() * (i + 1)); [c[i], c[k]] = [c[k], c[i]]; } cols.push(c); }
    const P = X.map((r, t) => Float64Array.from(cols, c => c[t]));
    const { R } = E.corrFromCov(E.covariance(P));
    perms.push(E.eigh(R, { vectors: false }).values);
  }
  const thr = Array.from({ length: N }, (_, j) => { const v = perms.map(e => e[j]).sort((a, b) => a - b); return v[Math.min(v.length - 1, Math.ceil(q * v.length) - 1)]; });
  return thr;
}

function postHeight() { if (embed && parent !== window) parent.postMessage({ type: "hfd-height", height: document.body.scrollHeight }, location.origin); }
window.addEventListener("message", ev => { if (ev.origin !== location.origin) return; const d = ev.data || {}; if (d.type === "theme" && (d.theme === "dark" || d.theme === "light")) { document.documentElement.setAttribute("data-theme", d.theme); render(); } });

// ---------------------------------------------------------------------------------------------
// tabs
// ---------------------------------------------------------------------------------------------

function renderPortfolio(p, v) {
  const ret = v.rp.reduce((a, x) => a * (1 + x), 1) ** (ann / v.T) - 1;
  const w = Array.from(v.w);
  tiles(p, [["Annualised return", pct(ret)], ["Volatility", pct(stdev(v.rp) * Math.sqrt(ann))], ["Max drawdown", pct(maxDrawdown(v.rp))],
    ["Holdings", String(w.filter(x => x !== 0).length)], ["Effective names", (1 / w.reduce((a, x) => a + x * x, 0)).toFixed(1)]]);
  let g = 1; const growth = v.rp.map(x => (g *= 1 + x));
  C.lines(block(p), { x: v.dates, series: [{ name: "growth of 1", values: growth }], title: "Portfolio growth (constant weights, rebalanced daily)", f: ".2f", xFmt: d => d.slice(0, 7) });
  heading(p, "Holdings", "h3");
  para(p, "Edit weights (any scale; they are normalised) and press Apply. Set a weight to 0 to exclude a holding; assets you do not hold still shape the statistical factors.");
  const box = block(p, "scroll hold");
  const order = v.assets.map((a, i) => i).sort((a, b) => (v.w[b] !== 0) - (v.w[a] !== 0) || v.groups[a].localeCompare(v.groups[b]) || v.assets[a].localeCompare(v.assets[b]));
  box.innerHTML = `<table><thead><tr><th>Asset</th><th>Group</th><th class="num">Weight</th></tr></thead><tbody>${order.map(i => `<tr><td>${v.assets[i]}</td><td>${v.groups[i]}</td><td class="num"><input type="number" step="0.01" min="0" data-a="${v.assets[i]}" value="${(v.w[i] * 100).toFixed(2)}"></td></tr>`).join("")}</tbody></table>`;
  const btns = block(p); btns.innerHTML = `<button id="apply-w" type="button">Apply weights</button> <button id="eq-w" type="button" class="ghost">Equal-weight the held assets</button> <button id="reset-w" type="button" class="ghost">Reset</button>`;
  $("#apply-w").onclick = () => { const h = {}; box.querySelectorAll("input").forEach(i => { const x = parseFloat(i.value); if (x > 0) h[i.dataset.a] = x; }); if (Object.keys(h).length) { state.data.hold = h; render(); } };
  $("#eq-w").onclick = () => { const h = {}; Object.keys(state.data.hold).forEach(a => (h[a] = 1)); state.data.hold = h; render(); };
  $("#reset-w").onclick = () => { state.data.hold = { ...state.data.hold0 }; render(); };
  if (state.data.messages.length) para(p, "Import notes: " + state.data.messages.join("; "));
}

function renderExposures(p, v) {
  if (!v.Fs || !v.fnames.length) { para(p, `Identified factors are available for daily data inside the factor library (${RANGE}) with at least one factor selected.`); return; }
  const x = exposuresCalc(v), r = x.reg;
  tiles(p, [["R-squared", r.r2.toFixed(2)], ["Alpha (annualised)", pct(r.params[0] * ann)], ["Residual volatility", pct(stdev(Array.from(r.resid)) * Math.sqrt(ann))], ["Observations", String(r.n)]]);
  const g = block(p, "grid2");
  const labels = v.fnames.map(f => `${f}`);
  C.barH(block(g), { labels, values: r.params.slice(1), errors: r.se.slice(1).map(s => 1.96 * s), title: "Factor betas (95% CI, Newey-West)", xLabel: "beta", f: ".2f" });
  const tot = x.fr.total;
  C.barH(block(g), { labels: [...labels, "specific"], values: [...x.fr.byFactor.map(b => b / tot), x.fr.specificVar / tot], title: `Variance decomposition (vol ${pct(Math.sqrt(tot * ann))})`, xLabel: "share of variance", f: ".0%" });
  const ord = x.hidx.map((i, r_) => [v.assets[i], x.contrib[r_] / tot]).sort((a, b) => b[1] - a[1]).slice(0, 15);
  C.barH(block(p), { labels: ord.map(o => o[0]), values: ord.map(o => o[1]), title: "Risk contribution by holding", xLabel: "share of variance", f: ".0%" });
  C.table(p, { columns: ["factor", "beta", "se", "t", "variance share", "source"], rows: v.fnames.map((f, k) => [f, r.params[k + 1], r.se[k + 1], r.t[k + 1], x.fr.byFactor[k] / tot, FINFO[f] ? (FINFO[f].proxy ? "proxy: " : "") + FINFO[f].source : ""]), caption: "Table view", formats: { "variance share": ".1%" } });
  para(p, "Economically identified factors only: a time-series regression of the portfolio's excess return on factor returns. Contributions are Euler allocations and can be negative when factors hedge each other. GROWTH_BM, INFL_TSY and OIL_EIA are public-domain proxies; sources and the proxy test are in the Data tab.");
  renderElectricity(p, v);
}

function renderStats(p, v) {
  const P = cached("pca|" + v.key + "|" + state.k, () => E.pca(v.X, { k: state.k, standardized: true }));
  const cnt = E.factorCounts(P.eigenvalues, v.N, v.T, Math.min(20, v.N - 2));
  const thr = state.pa && v.N <= 120 ? cached("pa|" + v.key, () => parallelAnalysis(v.X)) : null;
  let paCount = null; if (thr) { paCount = 0; for (let j = 0; j < v.N && P.eigenvalues[j] > thr[j]; j++) paCount++; }
  tiles(p, [["Marchenko-Pastur", cnt.MP], ["Bai-Ng ICp2", cnt.BN_ICp2], ["Eigenvalue ratio", cnt.ER], ["Kaiser (>1)", cnt.Kaiser], ["Parallel analysis", paCount ?? "off"], ["PC1 share", pct(P.eigenvalues[0] / P.eigenvalues.reduce((a, b) => a + b, 0))]]);
  const nshow = Math.min(30, v.N);
  const series = [{ name: "eigenvalue", values: Array.from(P.eigenvalues.slice(0, nshow)), markers: true }];
  if (thr) series.push({ name: "parallel analysis (95th pct of 10 permutations)", values: thr.slice(0, nshow), slot: 1 });
  C.lines(block(p), { x: Array.from({ length: nshow }, (_, i) => i + 1), series, title: "Scree plot (correlation eigenvalues, log scale)", logY: true, refs: [{ y: cnt.edge, label: `Marchenko-Pastur edge ${cnt.edge.toFixed(2)}` }], xFmt: i => `PC${i}` });
  const ctl = block(p); ctl.innerHTML = `<label>Rotation <select id="rot"><option value="none">none (principal components)</option><option value="varimax">varimax</option></select></label> <label><input type="checkbox" id="pa" ${state.pa ? "checked" : ""}> parallel analysis</label>`;
  $("#rot").value = state.rotation; $("#rot").onchange = e => { state.rotation = e.target.value; render(); };
  $("#pa").onchange = e => { state.pa = e.target.checked; render(); };
  let L = P.loadings, cols = Array.from({ length: P.k }, (_, j) => `PC${j + 1}`);
  if (state.rotation === "varimax" && P.k > 1) { L = E.varimax(P.loadings); cols = cols.map((c, j) => `F${j + 1}`); }
  const order = v.assets.map((a, i) => i).sort((a, b) => v.groups[a].localeCompare(v.groups[b]) || L[a][0] - L[b][0]);
  C.heatmap(block(p), { rows: order.map(i => `${v.assets[i]} (${v.groups[i]})`), cols, z: order.map(i => Array.from(L[i])), zmax: 1, title: "Factor loadings (correlation of each asset with each component)" });
  if (v.Fs && v.fnames.length) {
    const id = identify(P.scores, v.Fs, v.fnames);
    heading(p, "Statistical components vs identified factors", "h3");
    C.table(p, { columns: ["component", "R2", "label", "largest standardised coefficients", "best single factor", "corr"], rows: id.map((r, j) => [cols[j].replace("F", "PC"), r.r2, r.label, r.drivers, r.best, r.bestCorr]), caption: "Identification table", open: true, formats: { R2: ".2f", corr: "+.2f" } });
    para(p, "Identified: the selected factors explain at least half of the component's variance; partly: 0.2-0.5; latent: below 0.2.");
  }
  const S = cached("cov|" + v.key, () => E.covariance(v.X));
  const pr = cached("pcr|" + v.key + "|" + state.k, () => E.pcRisk(S, Array.from(v.w), state.k));
  C.barH(block(p), { labels: [...pr.shares.map((s, j) => `PC${j + 1}`), "rest"], values: [...pr.shares, pr.residualShare], title: `Portfolio variance by principal component (effective number of bets ${pr.enb.toFixed(2)})`, xLabel: "share of variance", f: ".0%" });
}

function renderCorr(p, v) {
  const S = cached("cov|" + v.key, () => E.covariance(v.X));
  const { R } = E.corrFromCov(S);
  const P = cached("pca|" + v.key + "|" + state.k, () => E.pca(v.X, { k: state.k, standardized: true }));
  const ctl = block(p); ctl.innerHTML = `<label>Order assets by <select id="ord"><option value="group">group, then first loading</option><option value="angle">angle in the PC2-PC3 plane (clusters)</option></select></label>`;
  $("#ord").value = state.order || "group"; $("#ord").onchange = e => { state.order = e.target.value; render(); };
  let order = v.assets.map((a, i) => i);
  if ((state.order || "group") === "angle" && P.k >= 3) order.sort((a, b) => Math.atan2(P.loadings[a][2], P.loadings[a][1]) - Math.atan2(P.loadings[b][2], P.loadings[b][1]));
  else order.sort((a, b) => v.groups[a].localeCompare(v.groups[b]) || P.loadings[a][0] - P.loadings[b][0]);
  let mc = 0; for (let i = 0; i < v.N; i++) for (let j = 0; j < v.N; j++) if (i !== j) mc += R[i][j];
  tiles(p, [["Average pairwise correlation", (mc / (v.N * (v.N - 1))).toFixed(2)], ["Assets", String(v.N)], ["Dates", String(v.T)]]);
  const show = order.slice(0, 120);
  C.heatmap(block(p), { rows: show.map(i => v.assets[i]), cols: show.map(i => v.assets[i]), z: show.map(i => show.map(j => R[i][j])), zmax: 1, title: "Asset correlation matrix" });
}

function hiddenCalc(v) {
  return cached("hid|" + v.key + "|" + Math.min(state.k, 5), () => {
    const mkt = v.F ? v.F.map((r, t) => r[0] + v.rf[t]) : v.X.map(r => r.reduce((a, b) => a + b, 0) / r.length);
    const names = [...new Set(v.groups)].sort().filter(g => v.groups.filter(x => x === g).length >= 2);
    const known = v.X.map((r, t) => Float64Array.from([mkt[t], ...names.map(g => { let s = 0, n = 0; v.groups.forEach((gg, j) => { if (gg === g) { s += r[j]; n++; } }); return s / n - mkt[t]; })]));
    const res = E.residualize(v.X, known);
    const RP = E.pca(res.resid, { k: Math.min(state.k, 5), standardized: true });
    return { res, RP, edge: E.mpEdge(v.N, v.T), groupsUsed: names };
  });
}

function renderHidden(p, v) {
  para(p, "Structure <b>beyond the market and the obvious grouping</b>: every asset is regressed on the market and on equal-weighted group factors, and the residuals are searched for common components. Residual eigenvalues above the Marchenko-Pastur edge are shared risks that the grouping misses.", "");
  const h = hiddenCalc(v);
  const above = Array.from(h.RP.eigenvalues).filter(x => x > h.edge).length;
  const r2 = Array.from(h.res.r2).sort((a, b) => a - b)[Math.floor(v.N / 2)];
  tiles(p, [["Residual components above the edge", String(above)], ["Median R2 of market + groups", r2.toFixed(2)], ["Marchenko-Pastur edge", h.edge.toFixed(2)], ["Groups used", String(h.groupsUsed.length)]]);
  const warn = block(p, "warn"); warn.textContent = "The group factors are averages of these same assets. With few assets per group they absorb part of any theme concentrated in a group and push residual eigenvalues above the edge, so read the count as an upper bound (on stocks the Python dashboard uses sector baskets of all S&P 500 members instead).";
  const nshow = Math.min(20, v.N);
  C.lines(block(p), { x: Array.from({ length: nshow }, (_, i) => i + 1), series: [{ name: "residual eigenvalue", values: Array.from(h.RP.eigenvalues.slice(0, nshow)), markers: true }], title: "Residual scree (log scale)", logY: true, refs: [{ y: h.edge, label: "Marchenko-Pastur edge" }], xFmt: i => `RPC${i}` });
  const ctl = block(p); ctl.innerHTML = `<label>Residual component <select id="rc">${Array.from({ length: h.RP.k }, (_, j) => `<option value="${j}">RPC${j + 1}</option>`).join("")}</select></label>`;
  $("#rc").value = String(Math.min(state.comp, h.RP.k - 1)); $("#rc").onchange = e => { state.comp = +e.target.value; render(); };
  const j = Math.min(state.comp, h.RP.k - 1);
  const ld = v.assets.map((a, i) => [a, v.groups[i], h.RP.loadings[i][j]]).sort((a, b) => b[2] - a[2]);
  const spread = list => new Set(list.map(x => x[1])).size;
  para(p, `The 20 largest positive loadings come from <b>${spread(ld.slice(0, 20))}</b> groups, the 20 largest negative from <b>${spread(ld.slice(-20))}</b>.`, "");
  const g = block(p, "grid2");
  const top = [...ld.slice(0, 12), ...ld.slice(-12).reverse()];
  const tb = block(g, "scroll"); tb.innerHTML = `<table><thead><tr><th>Asset</th><th>Group</th><th class="num">Loading</th></tr></thead><tbody>${top.map(r => `<tr><td>${r[0]}</td><td>${r[1]}</td><td class="num">${C.fmt(r[2], "+.3f")}</td></tr>`).join("")}</tbody></table>`;
  const gs = [...new Set(v.groups)].sort();
  const ov = gs.map(gname => Array.from({ length: h.RP.k }, (_, c) => v.assets.reduce((acc, a, i) => acc + (v.groups[i] === gname ? v.w[i] * h.RP.loadings[i][c] : 0), 0)));
  const keep = gs.map((gname, i) => ov[i].some(x => Math.abs(x) > 1e-12));
  C.heatmap(block(g), { rows: gs.filter((x, i) => keep[i]), cols: Array.from({ length: h.RP.k }, (_, c) => `RPC${c + 1}`), z: ov.filter((x, i) => keep[i]), title: "Portfolio exposure to residual components, by group", f: ".3f", cell: 34 });
  if (v.Fs && v.fnames.length) {
    const id = identify(h.RP.scores, v.Fs, v.fnames);
    heading(p, "Do the identified factors explain the residual components?", "h3");
    C.table(p, { columns: ["component", "R2", "label", "largest standardised coefficients", "best single factor", "corr"], rows: id.map((r, c) => [`RPC${c + 1}`, r.r2, r.label, r.drivers, r.best, r.bestCorr]), caption: "Identification of residual components", open: true, formats: { R2: ".2f", corr: "+.2f" } });
  }
}

function renderDynamics(p, v) {
  const ctl = block(p); ctl.innerHTML = `<label>Rolling window <select id="win"><option value="126">126 days</option><option value="252">252 days</option><option value="504">504 days</option></select></label>`;
  $("#win").value = String(state.window); $("#win").onchange = e => { state.window = +e.target.value; render(); };
  const W = Math.min(state.window, Math.floor(v.T / 2)), step = Math.max(5, Math.floor(W / 6));
  if (v.Fs && v.fnames.length) {
    const y = v.rp.map((x, t) => x - v.rf[t]);
    const rb = cached(`rb|${v.key}|${W}`, () => E.rollingBetas(y, v.Fs, W, step));
    const show = v.fnames.slice(0, 5);
    C.lines(block(p), { x: rb.map(r => v.dates[r.end]), series: show.map((f, k) => ({ name: f, values: rb.map(r => (r.params ? r.params[k + 1] : NaN)), slot: k })), title: `Rolling betas (${W}-day window; first five selected factors)`, f: ".2f", xFmt: d => d.slice(0, 7) });
  }
  const rs = cached(`rs|${v.key}|${W}`, () => E.rollingStructure(v.X, Array.from(v.w), W, step));
  C.lines(block(p), { x: rs.map(r => v.dates[r.end]), series: [{ name: "mean correlation", values: rs.map(r => r.meanCorr) }, { name: "PC1 share (assets)", values: rs.map(r => r.pc1) }, { name: "absorption ratio (top 20%)", values: rs.map(r => r.absorption) }, { name: "PC1 share of portfolio variance", values: rs.map(r => r.portPC1) }], title: "Concentration over time", f: ".2f", xFmt: d => d.slice(0, 7) });
  C.lines(block(p), { x: rs.map(r => v.dates[r.end]), series: [{ name: "effective number of bets", values: rs.map(r => r.portENB) }], title: "Portfolio effective number of bets (all principal components)", f: ".2f", xFmt: d => d.slice(0, 7) });
}

function renderShocks(p, v) {
  if (!v.Fs || !v.fnames.length) { para(p, `The shock simulator needs the identified-factor library (daily data ${RANGE}).`); return; }
  const x = exposuresCalc(v), beta = x.reg.params.slice(1);
  para(p, "Factor moves over past episodes applied to <b>the current</b> betas (first-order: ignores alpha, specific risk and compounding). Only public factors are available here (Ken French, Fed and Treasury yields, EIA oil); where the sample covers an episode, the realised return is shown.", "");
  const rows = BUNDLE.episodes.map(ep => {
    const mv = v.fnames.map(f => ep.moves[f]);
    const complete = mv.every(m => m !== null);
    const contrib = mv.map((m, k) => (m === null ? 0 : m * beta[k]));
    const pred = contrib.reduce((a, b) => a + b, 0);
    let real = null; const i0 = v.dates.findIndex(d => d > ep.start), i1 = v.dates.findIndex(d => d > ep.end);
    if (i0 > 0 && v.dates[i0 - 1] <= ep.start && (i1 === -1 ? v.dates[v.dates.length - 1] >= ep.end : true)) { const end = i1 === -1 ? v.T : i1; real = v.rp.slice(i0, end).reduce((a, r) => a * (1 + r), 1) - 1; }
    return { ep, complete, pred, contrib, real };
  });
  const tb = block(p, "scroll");
  tb.innerHTML = `<table><thead><tr><th>Episode</th><th>Window</th><th class="num">Days</th><th class="num">Predicted</th><th class="num">Realised</th><th>Note</th></tr></thead><tbody>${rows.map((r, i) => `<tr><td><a href="#" data-ep="${i}">${r.ep.name}</a></td><td>${r.ep.start} .. ${r.ep.end}</td><td class="num">${r.ep.days}</td><td class="num">${r.complete ? C.fmt(r.pred, "+.1%") : ""}</td><td class="num">${r.real === null ? "" : C.fmt(r.real, "+.1%")}</td><td>${r.complete ? "" : `partial ${C.fmt(r.pred, "+.1%")}: missing ${v.fnames.filter((f, k) => r.ep.moves[f] === null).join(", ")}`}</td></tr>`).join("")}</tbody></table>`;
  tb.querySelectorAll("a[data-ep]").forEach(a => (a.onclick = e => { e.preventDefault(); state.episode = +a.dataset.ep; render(); }));
  const r = rows[Math.min(state.episode, rows.length - 1)];
  C.barH(block(p), { labels: v.fnames, values: r.contrib, title: `${r.ep.name}: predicted ${C.fmt(r.pred, "+.1%")} by factor`, xLabel: "return contribution", f: ".1%" });
  heading(p, "Custom shock (in standard deviations of each factor's daily return)", "h3");
  const sig = v.fnames.map((f, k) => stdev(v.Fs.map(r_ => r_[k])));
  const sl = block(p, "slider-row");
  sl.innerHTML = v.fnames.map((f, k) => `<label>${f} <input type="range" min="-5" max="5" step="0.5" value="${state.shocks[f] || 0}" data-f="${f}"><span>${state.shocks[f] || 0} sd</span></label>`).join("");
  const out = block(p);
  const upd = () => { const c = v.fnames.map((f, k) => beta[k] * (state.shocks[f] || 0) * sig[k]); out.innerHTML = ""; tiles(out, [["Predicted portfolio return", C.fmt(c.reduce((a, b) => a + b, 0), "+.2%")]]); if (c.some(z => z !== 0)) C.barH(block(out), { labels: v.fnames, values: c, title: "Contribution by factor", f: ".2%" }); postHeight(); };
  sl.querySelectorAll("input").forEach(i => (i.oninput = () => { state.shocks[i.dataset.f] = +i.value; i.nextElementSibling.textContent = `${i.value} sd`; upd(); }));
  upd();
  heading(p, "Principal-component shock", "h3");
  const P = cached("pcov|" + v.key + "|" + state.k, () => E.pca(v.X, { k: state.k, standardized: false }));
  const pc = block(p); pc.innerHTML = `<label>Component <select id="pcs">${Array.from({ length: P.k }, (_, j) => `<option value="${j}">PC${j + 1}</option>`).join("")}</select></label> <label>Size (sd of the daily score) <input type="range" id="pcsz" min="-5" max="5" step="0.5" value="${state.pcShock.size}"><span id="pcszv">${state.pcShock.size}</span></label>`;
  $("#pcs").value = String(Math.min(state.pcShock.comp, P.k - 1));
  const pout = block(p);
  const pupd = () => { const j = +$("#pcs").value, s = +$("#pcsz").value; state.pcShock = { comp: j, size: s }; $("#pcszv").textContent = s; const port = v.assets.reduce((a, _, i) => a + v.w[i] * P.loadings[i][j] * s, 0); pout.innerHTML = ""; tiles(pout, [["Portfolio return", C.fmt(port, "+.2%")]]); };
  $("#pcs").onchange = pupd; $("#pcsz").oninput = pupd; pupd();
}

function renderResearch(p) {
  const R = BUNDLE.research;
  para(p, "Pre-registered results on CRSP S&P 500 stocks (1962-2024) and Ken French industries (1926-2026). The full write-ups are in the repository's reports folder. Only aggregates are shown here.", "");
  heading(p, "Scorecard", "h3");
  const h = R.holm || {};
  const box = block(p, "scroll");
  box.innerHTML = `<table><thead><tr><th>Hypothesis</th><th>Prediction</th><th>Result</th></tr></thead><tbody>
<tr><td><b>H1</b> 5 PCA factors beat a 1-factor covariance for out-of-sample minimum-variance risk</td><td>supported</td><td>supported: ${C.fmt(Math.expm1(R.e1.H1.mean), "+.1%")} volatility, t ${R.e1.H1.t.toFixed(2)}, Holm p ${h.H1 ? h.H1.p_holm.toExponential(1) : ""}</td></tr>
<tr><td><b>H2</b> the top-5 factor subspace drifts (adjacent years more alike than five years apart)</td><td>supported</td><td>supported: ${R.e2.H2.mean_S5_gap1.toFixed(3)} vs ${R.e2.H2.mean_S5_gap5.toFixed(3)}, t ${R.e2.H2.t.toFixed(2)}</td></tr>
<tr><td><b>H3</b> absorption-ratio shifts add to trailing volatility in forecasting next-month drawdowns</td><td>not supported</td><td>supported but tiny: Clark-West t 1.95, Holm p ${h.H3 ? h.H3.p_holm.toFixed(3) : ""}, out-of-sample R2 +0.27%</td></tr>
<tr><td><b>H4</b> PCA risk budgeting has lower realised volatility than equal weight</td><td>supported</td><td>supported: ${C.fmt(Math.expm1(R.e4.crsp.tests.H4.ln_vol_ratio), "+.1%")} (stocks), ${C.fmt(Math.expm1(R.e4.ind.tests.H4.ln_vol_ratio), "+.1%")} (industries); not period-robust on stocks</td></tr>
<tr><td><b>C1</b> a residual component of 2023-26 S&P 500 returns tracks an AI-infrastructure basket (|corr| >= 0.6)</td><td>supported</td><td>not supported: best |corr| 0.557; placebo 2017-19 held</td></tr></tbody></table>`;
  heading(p, "1. How many factors are meaningful?", "h3");
  const g1 = block(p, "grid2");
  C.lines(block(g1), { x: R.e1.profile.k, series: [{ name: "unconstrained minimum variance", values: R.e1.profile.gmv_pct }, { name: "long-only, 5% cap", values: R.e1.profile.longonly_pct, slot: 1 }], title: "Out-of-sample volatility vs a 1-factor model (%)", f: ".1f", xFmt: k => `k=${k}`, refs: [{ y: 0 }] });
  const cr = R.e1.criteria;
  C.lines(block(g1), { x: cr.eval_year, series: [{ name: "parallel analysis", values: cr.PA }, { name: "Marchenko-Pastur", values: cr.MP, slot: 1 }, { name: "Bai-Ng ICp2", values: cr.BN_ICp2, slot: 2 }, { name: "eigenvalue ratio", values: cr.ER, slot: 3 }], title: "Estimated number of factors by evaluation year", f: ".0f" });
  para(p, `Criteria disagree (medians: eigenvalue ratio 1, Bai-Ng 2, Onatski 2, Marchenko-Pastur 7, parallel analysis 9); for unconstrained risk the gains continue to about 13 factors, for long-only books they stop after 5-7. Only ${R.e1.H1_s5.median_identified} of the top 10 components are explained by standard economic factors (median); all counts rose over the decades.`);
  heading(p, "2. How stable are PCA components?", "h3");
  const g2 = block(p, "grid2");
  C.lines(block(g2), { x: R.e2.decay.gap, series: [{ name: "top-5 subspace similarity", values: R.e2.decay.S5, markers: true }], title: "Similarity falls with the gap between windows (years)", f: ".2f", refs: [{ y: R.e2.H2_s5.mean_S5_noise, label: "same-structure benchmark" }] });
  C.bars(block(g2), { categories: R.e2.median_cos_gap1.map((_, j) => `PC${j + 1}`), series: [{ name: "median |cos|, adjacent years", values: R.e2.median_cos_gap1 }], title: "Only PC1 is stable year to year", f: ".2f" });
  para(p, `Varimax-rotated factors are far more stable (${R.e2.H2_s2.mean_vmx.toFixed(2)} vs ${R.e2.H2_s2.mean_pca.toFixed(2)} matched similarity); the eigengap predicts which components are unstable (Spearman ${R.e2.H2_s1.spearman.toFixed(2)}).`);
  heading(p, "3. Can latent factors predict drawdowns?", "h3");
  C.lines(block(p), { x: R.e3.gain.month, series: [{ name: "cumulative squared-error gain (x 1e4)", values: R.e3.gain.cum }], title: "Out-of-sample gain from adding the absorption-ratio shift (1950-2026)", f: ".1f", refs: [{ y: 0 }] });
  para(p, "Statistically detectable, economically tiny: out-of-sample R2 +0.27%, no era significant on its own, no improvement in detecting the worst 10% of months, and nothing at the stock level.");
  heading(p, "4. Does factor-based diversification lower realised risk?", "h3");
  const S = ["EW", "CW", "MV", "ERC", "PRB", "FC"], names = ["equal", "cap", "min var", "risk parity", "PCA risk budget", "factor-neutral"];
  C.bars(block(p), { categories: names, series: [{ name: "S&P 500 stocks 1964-2024", values: S.map(s => R.e4.crsp.metrics[s].vol * 100) }, { name: "49 industries 1964-2026", values: S.map(s => R.e4.ind.metrics[s].vol * 100), slot: 1 }], title: "Realised volatility (% per year)", f: ".1f" });
  C.table(p, { columns: ["strategy", "vol", "net Sharpe (10 bp)", "max drawdown", "turnover/yr", "effective bets"], rows: S.map((s, i) => { const m = R.e4.crsp.metrics[s]; return [names[i], m.vol, m.sharpe, m.mdd, m.turnover_ann, m.enb_exante]; }), caption: "S&P 500 stocks (table)", formats: { vol: ".1%", "net Sharpe (10 bp)": ".2f", "max drawdown": ".1%", "turnover/yr": ".1f", "effective bets": ".2f" } });
  para(p, "Spreading risk across principal factors cuts volatility vs equal weight by lowering the market factor's share of variance from 97% to 30%, but minimum variance is lower still, plain risk parity does as well on stocks, the book turns over about 10 times a year, and in 1980-1999 it was riskier than equal weight.");
  heading(p, "5. Sample period", "h3");
  para(p, "The factor structure strengthened over time (PC1 share of stock variance 17% in 1963-79, 36% in 2013-24). H1 and H2 hold in every era and window length; the stock-level H4 result reverses in 1980-1999.");
  heading(p, "Case study: a hidden AI-infrastructure factor", "h3");
  const tl = R.c1.timeline;
  C.lines(block(p), { x: tl.end, series: [{ name: "max |corr| of the AI basket with residual PCs 1-3", values: tl.max_abs_corr, markers: true }], title: "Rolling one-year windows, S&P 500 after market and 11 GICS sectors (exploratory)", f: ".2f", refs: [{ y: 0.6, label: "pre-registered bar" }], xFmt: d => String(d).slice(0, 7) });
  const c1 = R.c1.top30;
  const tb = block(p, "scroll");
  tb.innerHTML = `<table><thead><tr><th>Residual component (2023-26)</th><th>30 largest same-sign loadings</th><th>Sectors</th></tr></thead><tbody>${["RPC1", "RPC2"].map(k => `<tr><td>${k}</td><td>${c1[k].members.join(", ")}</td><td>${Object.entries(c1[k].sectors).map(([s, n]) => `${s} ${n}`).join("; ")}</td></tr>`).join("")}</tbody></table>`;
}

function renderData(p) {
  const link = (url, text) => `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(text)}</a>`;
  para(p, `Everything in this terminal is public data. The daily sample runs from ${META.start} to ${META.end}: it ends where the Ken French data library ends, which is updated once a month, a few weeks after the month closes. The sources below are downloaded by the project's refresh script; this bundle was built on ${META.built}.`, "");
  heading(p, "Sources and data end dates", "h3");
  const t1 = block(p, "scroll");
  t1.innerHTML = `<table><thead><tr><th>Source</th><th>Feeds</th><th>Data to</th><th>Downloaded</th></tr></thead><tbody>${META.sources.map(s => `<tr><td>${link(s.url, s.name)}</td><td>${esc(s.feeds)}</td><td class="d">${esc(s.end)}</td><td class="d">${esc(s.checked || "")}${/failed/.test(s.status) ? " (download failed: previous copy)" : ""}</td></tr>`).join("")}</tbody></table>`;
  heading(p, "Factors", "h3");
  const t2 = block(p, "scroll");
  t2.innerHTML = `<table><thead><tr><th>Code</th><th>Factor</th><th>Construction and source</th><th>Proxy test</th></tr></thead><tbody>${META.factorInfo.map(f => `<tr><td>${esc(f.code)}</td><td>${esc(f.label)}${f.proxy ? ' <span class="pill">proxy</span>' : ""}</td><td>${esc(f.source)}; ${link(f.url, f.sourceGroup)}</td><td>${f.proxy ? `stand-in for ${esc(f.proxy.for.toLowerCase())} (local series: ${esc(f.proxy.localSource)}): daily correlation ${f.proxy.corr.toFixed(3)}, ${f.proxy.start} .. ${f.proxy.end}` : ""}</td></tr>`).join("")}</tbody></table>`;
  para(p, `A proxy is a public-domain stand-in for a series that the project's local research library takes from licensed or non-redistributable data. It ships here only if its daily returns correlate at least ${META.proxyBar} with the local series from 2016 on (R-squared at least 0.5), a rule written down before any correlation was computed (docs/public_proxies.md in the repository). GROWTH_BM passed, but it correlates about -0.9 with HML: in public data, growth is close to the mirror image of value, because both sort on book-to-market. It is unticked by default; read it with HML or instead of it. SEMIS_EQ and ENERGY_EQ are industry factors in their own right, not proxies.`);
  heading(p, "Exposures that stay local-only", "h3");
  const t3 = block(p, "scroll");
  t3.innerHTML = `<table><thead><tr><th>Exposure</th><th>Local series</th><th>Best public candidate</th><th class="num">Correlation</th><th>Why it is not here</th></tr></thead><tbody>${META.localOnly.map(d => `<tr><td>${esc(d.exposure)}</td><td>${esc(d.local)}: ${esc(d.localSource)}</td><td>${esc(d.candidate || "none")}</td><td class="num">${d.corr === null ? "" : d.corr.toFixed(3)}</td><td>${esc(d.reason)}</td></tr>`).join("")}</tbody></table>`;
  para(p, `Electricity demand is covered here by a monthly macro proxy instead (EIA-861M retail sales, in the Exposures tab). The local-only series run in the project's Python dashboard.`);
}

// ---------------------------------------------------------------------------------------------
// shell
// ---------------------------------------------------------------------------------------------

function setupFilters() {
  const d = state.data;
  const years = [...new Set(d.dates.map(x => x.slice(0, 4)))];
  $("#f-start").innerHTML = years.map(y => `<option>${y}</option>`).join("");
  $("#f-end").innerHTML = years.map(y => `<option>${y}</option>`).join("");
  $("#f-start").value = d.dates[state.start].slice(0, 4); $("#f-end").value = d.dates[state.end].slice(0, 4);
  $("#f-k").innerHTML = Array.from({ length: 10 }, (_, i) => `<option>${i + 1}</option>`).join(""); $("#f-k").value = String(state.k);
  $("#f-factors").innerHTML = d.F ? d.factorNames.map((f, i) => `<label title="${esc(FINFO[f] ? FINFO[f].source : "")}"><input type="checkbox" value="${f}" ${state.factors.includes(f) ? "checked" : ""}> ${f} - ${d.factorLabels[i]}${FINFO[f] && FINFO[f].proxy ? ' <span class="pill">proxy</span>' : ""}</label>`).join("") + "<span class='note pick-note'>GROWTH_BM and HML both sort on book-to-market (correlation about -0.9): tick one of the two. Sources and the proxy test: Data tab.</span>" : "<span class='note'>not available for these dates</span>";
  $("#f-factors").querySelectorAll("input").forEach(i => (i.onchange = () => { state.factors = [...$("#f-factors").querySelectorAll("input:checked")].map(x => x.value); render(); }));
}

function applyPeriod() {
  const d = state.data, ys = $("#f-start").value, ye = $("#f-end").value;
  let s = d.dates.findIndex(x => x.slice(0, 4) >= ys), e = d.dates.length - 1 - [...d.dates].reverse().findIndex(x => x.slice(0, 4) <= ye);
  if (s < 0) s = 0; if (e < s + 60) e = Math.min(d.dates.length - 1, s + 60);
  state.start = s; state.end = e; render();
}

function useData(d) {
  state.data = d; d.hold0 = { ...d.hold };
  state.start = 0; state.end = d.dates.length - 1;
  state.factors = d.F ? d.factorNames.filter(f => (d.defaultFactors || d.factorNames).includes(f)) : [];
  memo.clear(); setupFilters(); render();
}

function render() {
  const v = view();
  $("#subtitle").textContent = `${state.data.label}: ${v.N} assets x ${v.T} days, ${v.dates[0]} .. ${v.dates[v.T - 1]}; portfolio of ${Array.from(v.w).filter(x => x !== 0).length} holdings`;
  const nav = $("#tabs");
  nav.innerHTML = TABS.map(([id, name]) => `<button role="tab" aria-selected="${id === state.tab}" data-t="${id}">${name}</button>`).join("");
  nav.querySelectorAll("button").forEach(b => (b.onclick = () => { state.tab = b.dataset.t; render(); }));
  const p = $("#panel"); p.innerHTML = "";
  try {
    ({ portfolio: renderPortfolio, exposures: renderExposures, stats: renderStats, corr: renderCorr, hidden: renderHidden, dynamics: renderDynamics, shocks: renderShocks, research: renderResearch, data: renderData })[state.tab](p, v);
  } catch (err) { para(p, `Could not compute this view: ${err.message}`, "warn"); console.error(err); }
  postHeight();
}

$("#f-source").onchange = e => { $("#upload").hidden = e.target.value !== "upload"; if (e.target.value === "sample") useData(sampleData()); postHeight(); };
$("#f-start").onchange = applyPeriod; $("#f-end").onchange = applyPeriod;
$("#f-k").onchange = e => { state.k = +e.target.value; render(); };
$("#u-load").onclick = async () => {
  const read = f => (f ? f.text() : Promise.resolve(null));
  try {
    const [r, h, g] = await Promise.all([read($("#u-returns").files[0]), read($("#u-holdings").files[0]), read($("#u-groups").files[0])]);
    if (!r) throw new Error("choose a returns or prices file");
    const d = uploadData(r, h, g);
    $("#u-report").textContent = d.messages.join("\n") || "ok";
    useData(d);
  } catch (err) { $("#u-report").textContent = "Could not read the files: " + err.message; postHeight(); }
};
window.addEventListener("resize", () => { clearTimeout(window.__rz); window.__rz = setTimeout(render, 200); });
if (embed) document.body.classList.add("embed");
$("#asof").innerHTML = "Public data to: " + META.sources.map(s => `${esc(s.short)} ${esc(s.end)}`).join(" &middot; ") + ` (<a href="?tab=data${embed ? "&embed=1" : ""}" data-t="data">sources</a>)`;
$("#asof a").onclick = e => { e.preventDefault(); state.tab = "data"; render(); };
useData(sampleData());
window.__hfdReady = true;

// ?selftest=1 renders every tab once and writes a JSON report into <pre id="selftest"> (used by headless checks)
if (new URLSearchParams(location.search).get("selftest") === "1") {
  const report = { tabs: {}, errors: [] };
  const orig = console.error;
  console.error = (...a) => { report.errors.push(a.map(String).join(" ")); orig(...a); };
  for (const [id] of TABS) {
    state.tab = id;
    const t0 = performance.now();
    render();
    const warn = [...document.querySelectorAll("#panel .warn")].map(w => w.textContent).filter(t => t.startsWith("Could not"));
    report.tabs[id] = { ms: Math.round(performance.now() - t0), svgs: document.querySelectorAll("#panel svg").length, tables: document.querySelectorAll("#panel table").length, failed: warn };
  }
  const pre = document.createElement("pre"); pre.id = "selftest"; pre.textContent = JSON.stringify(report); document.body.appendChild(pre);
  state.tab = new URLSearchParams(location.search).get("tab") || "portfolio"; render();
}
