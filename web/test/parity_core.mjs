// JS engine vs Python engine on the same (quantised) bundle data. Shared by parity.mjs (Node, used in CI)
// and parity.html (any browser, for machines without Node).
export function runParity(E, BUNDLE, G, log = console.log) {
  let fails = 0, checks = 0;
  function close(name, a, b, rtol = 1e-8, atol = 1e-10) {
    checks++;
    const ok = Math.abs(a - b) <= atol + rtol * Math.abs(b);
    if (!ok) { fails++; log(`FAIL ${name}: js ${a} vs py ${b}`); }
  }
  function same(name, a, b) { checks++; if (JSON.stringify(a) !== JSON.stringify(b)) { fails++; log(`FAIL ${name}: js ${JSON.stringify(a)} vs py ${JSON.stringify(b)}`); } }
  function arr(name, A, B, rtol, atol) { if (A.length !== B.length) { checks++; fails++; log(`FAIL ${name}: length ${A.length} vs ${B.length}`); return; } A.forEach((v, i) => close(`${name}[${i}]`, v, B[i], rtol, atol)); }

  const X = BUNDLE.returns.map(r => Float64Array.from(r, v => v / 1e6));
  const F = BUNDLE.factors.values.map(r => Float64Array.from(r, v => v / 1e6));
  const rf = BUNDLE.factors.rf.map(v => v / 1e6);
  const T = X.length, N = X[0].length;
  const wmap = Object.fromEntries(BUNDLE.holdings.map(h => [h.asset, h.weight]));
  const tot = BUNDLE.holdings.reduce((a, h) => a + h.weight, 0);
  const w = Float64Array.from(BUNDLE.assets, a => (wmap[a] || 0) / tot);

  const P = E.pca(X, { k: 5, standardized: true });
  arr("eig10", Array.from(P.eigenvalues.slice(0, 10)), G.eig10, 1e-9);
  arr("explained5", P.explained, G.explained5, 1e-9);
  for (let i = 0; i < 5; i++) arr(`loadings[${i}]`, Array.from(P.loadings[i].slice(0, 3)), G.loadings_first5[i], 1e-7, 1e-9);
  const C = E.factorCounts(P.eigenvalues, N, T, 20);
  for (const k of ["MP", "BN_ICp2", "ER", "Kaiser"]) close(`counts.${k}`, C[k], G.counts[k], 0, 0);
  close("counts.edge", C.edge, G.counts.edge, 1e-12);
  const VM = E.varimax(P.loadings);
  for (let i = 0; i < 5; i++) arr(`varimax[${i}]`, Array.from(VM[i]), G.varimax_first5[i], 1e-5, 1e-6);

  const rp = X.map(r => E.dot(r, w));
  const y = rp.map((v, t) => v - rf[t]);
  const R = E.ols(y, F, { hacLags: 5 });
  arr("betas", R.params.slice(1), G.betas, 1e-8, 1e-10);
  arr("beta_se", R.se.slice(1), G.beta_se, 1e-7, 1e-10);
  close("alpha_ann", R.params[0] * 252, G.alpha_ann, 1e-7, 1e-10);
  close("r2", R.r2, G.r2, 1e-10);

  const S = E.covariance(X);
  const pr = E.pcRisk(S, w, 5);
  arr("pc_shares5", pr.shares, G.pc_shares5, 1e-7, 1e-10);
  close("enb", pr.enb, G.enb, 1e-7);

  // residual PCA after the market and equal-weighted group factors (groups with >= 2 members, sorted)
  const mkt = F.map((r, t) => r[0] + rf[t]);
  const groupNames = [...new Set(BUNDLE.groups)].sort().filter(g => BUNDLE.groups.filter(x => x === g).length >= 2);
  const known = X.map((r, t) => Float64Array.from([mkt[t], ...groupNames.map(g => {
    let s = 0, n = 0; BUNDLE.groups.forEach((gg, j) => { if (gg === g) { s += r[j]; n++; } }); return s / n - mkt[t];
  })]));
  same("known columns", ["MKT", ...groupNames.map(g => "G:" + g)], G.known_columns);
  const res = E.residualize(X, known);
  const RP = E.pca(res.resid, { k: 3, standardized: true });
  arr("resid_eig5", Array.from(RP.eigenvalues.slice(0, 5)), G.resid_eig5, 1e-8);
  close("resid_above_edge", Array.from(RP.eigenvalues).filter(v => v > E.mpEdge(N, T)).length, G.resid_above_edge, 0, 0);

  const rs = E.rollingStructure(X, w, 252, 126);
  same("rolling length", rs.length, G.rolling.length);
  rs.forEach((r, i) => { if (!G.rolling[i]) return; for (const k of ["pc1", "absorption", "meanCorr", "portPC1", "portENB"]) close(`rolling[${i}].${k}`, r[k], G.rolling[i][k], 1e-7, 1e-10); });
  const rb = E.rollingBetas(y, F, 252, 252);
  rb.forEach((r, i) => arr(`rolling_betas[${i}]`, r.params, G.rolling_betas[i], 1e-7, 1e-10));

  // monthly electricity-demand regression (calendar months, compounded; Newey-West)
  const el = BUNDLE.electricity;
  const news = new Map(el.months.map((m, i) => [m, el.news[i]]));
  const M = E.monthlyCompound(BUNDLE.dates, [rp, rf, mkt], el.minDays);
  const ym = [], Xm = [], used = [];
  M.months.forEach((m, i) => {
    const nv = news.get(m);
    if (nv === null || nv === undefined) return;
    ym.push(M.values[0][i] - M.values[1][i]); Xm.push(Float64Array.from([M.values[2][i] - M.values[1][i], nv / 1e6])); used.push(m);
  });
  const RM = E.ols(ym, Xm, { hacLags: el.hacLags });
  same("monthly months", [ym.length, used[0], used[used.length - 1]], [G.monthly.n, G.monthly.first, G.monthly.last]);
  arr("monthly.betas", RM.params.slice(1), G.monthly.betas, 1e-8, 1e-10);
  arr("monthly.se", RM.se.slice(1), G.monthly.se, 1e-7, 1e-10);
  close("monthly.alpha_ann", RM.params[0] * 12, G.monthly.alpha_ann, 1e-7, 1e-10);
  close("monthly.r2", RM.r2, G.monthly.r2, 1e-9);

  return { checks, fails };
}
