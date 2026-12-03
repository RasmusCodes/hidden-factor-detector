// JS engine vs Python engine on the same (quantised) bundle data.  Run: node web/test/parity.mjs
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import * as E from "../engine.js";
import { BUNDLE } from "../data/bundle.js";

const here = dirname(fileURLToPath(import.meta.url));
const G = JSON.parse(readFileSync(join(here, "golden.json"), "utf8"));
let fails = 0, checks = 0;
function close(name, a, b, rtol = 1e-8, atol = 1e-10) {
  checks++;
  const ok = Math.abs(a - b) <= atol + rtol * Math.abs(b);
  if (!ok) { fails++; console.log(`FAIL ${name}: js ${a} vs py ${b}`); }
}
function arr(name, A, B, rtol, atol) { if (A.length !== B.length) { fails++; console.log(`FAIL ${name}: length ${A.length} vs ${B.length}`); return; } A.forEach((v, i) => close(`${name}[${i}]`, v, B[i], rtol, atol)); }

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
checks++; if (JSON.stringify(["MKT", ...groupNames.map(g => "G:" + g)]) !== JSON.stringify(G.known_columns)) { fails++; console.log("FAIL known columns", groupNames); }
const res = E.residualize(X, known);
const RP = E.pca(res.resid, { k: 3, standardized: true });
arr("resid_eig5", Array.from(RP.eigenvalues.slice(0, 5)), G.resid_eig5, 1e-8);
close("resid_above_edge", Array.from(RP.eigenvalues).filter(v => v > E.mpEdge(N, T)).length, G.resid_above_edge, 0, 0);

const rs = E.rollingStructure(X, w, 252, 126);
checks++; if (rs.length !== G.rolling.length) { fails++; console.log("FAIL rolling length", rs.length, G.rolling.length); }
rs.forEach((r, i) => { if (!G.rolling[i]) return; for (const k of ["pc1", "absorption", "meanCorr", "portPC1", "portENB"]) close(`rolling[${i}].${k}`, r[k], G.rolling[i][k], 1e-7, 1e-10); });
const rb = E.rollingBetas(y, F, 252, 252);
rb.forEach((r, i) => arr(`rolling_betas[${i}]`, r.params, G.rolling_betas[i], 1e-7, 1e-10));

console.log(`${checks - fails} of ${checks} checks match`);
if (fails) process.exit(1);
