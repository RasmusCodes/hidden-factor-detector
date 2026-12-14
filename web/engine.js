// Hidden Factor Detector - browser engine (ES module, no dependencies).
// A port of the parts of the Python package `hfd` that the web terminal needs. Parity with Python
// is checked by web/test/parity.mjs against golden values exported by scripts/export_web.py.
// Matrices are arrays of Float64Array rows; data matrices are T x N (rows = dates).

export const LOG2PI = Math.log(2 * Math.PI);

export function zeros(n, m) { const out = []; for (let i = 0; i < n; i++) out.push(new Float64Array(m)); return out; }
export function eye(n) { const A = zeros(n, n); for (let i = 0; i < n; i++) A[i][i] = 1; return A; }
export function transpose(A) { const n = A.length, m = A[0].length, B = zeros(m, n); for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) B[j][i] = A[i][j]; return B; }
export function matmul(A, B) {
  const n = A.length, k = B.length, m = B[0].length, C = zeros(n, m);
  for (let i = 0; i < n; i++) { const Ai = A[i], Ci = C[i]; for (let p = 0; p < k; p++) { const a = Ai[p]; if (a === 0) continue; const Bp = B[p]; for (let j = 0; j < m; j++) Ci[j] += a * Bp[j]; } }
  return C;
}
export function matvec(A, x) { const out = new Float64Array(A.length); for (let i = 0; i < A.length; i++) { let s = 0; const r = A[i]; for (let j = 0; j < r.length; j++) s += r[j] * x[j]; out[i] = s; } return out; }
export function dot(a, b) { let s = 0; for (let i = 0; i < a.length; i++) s += a[i] * b[i]; return s; }

// ---------------------------------------------------------------------------------------------
// covariance and correlation
// ---------------------------------------------------------------------------------------------

export function colMeans(X) { const T = X.length, N = X[0].length, mu = new Float64Array(N); for (const r of X) for (let j = 0; j < N; j++) mu[j] += r[j]; for (let j = 0; j < N; j++) mu[j] /= T; return mu; }

export function center(X) { const mu = colMeans(X); return { Xc: X.map(r => { const o = new Float64Array(r.length); for (let j = 0; j < r.length; j++) o[j] = r[j] - mu[j]; return o; }), mu }; }

export function covariance(X, ddof = 1) {
  const { Xc } = center(X); const T = Xc.length, N = Xc[0].length, S = zeros(N, N);
  for (const r of Xc) for (let i = 0; i < N; i++) { const ri = r[i]; if (ri === 0) continue; const Si = S[i]; for (let j = i; j < N; j++) Si[j] += ri * r[j]; }
  for (let i = 0; i < N; i++) for (let j = i; j < N; j++) { S[i][j] /= (T - ddof); S[j][i] = S[i][j]; }
  return S;
}

export function corrFromCov(S) {
  const N = S.length, sd = new Float64Array(N);
  for (let i = 0; i < N; i++) sd[i] = Math.sqrt(S[i][i]);
  const R = zeros(N, N);
  for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) R[i][j] = i === j ? 1 : S[i][j] / (sd[i] * sd[j]);
  return { R, sd };
}

export function standardize(X) {
  const { Xc, mu } = center(X); const T = Xc.length, N = Xc[0].length, sd = new Float64Array(N);
  for (const r of Xc) for (let j = 0; j < N; j++) sd[j] += r[j] * r[j];
  for (let j = 0; j < N; j++) sd[j] = Math.sqrt(sd[j] / (T - 1));
  return { Z: Xc.map(r => r.map((v, j) => v / sd[j])), mu, sd };
}

// ---------------------------------------------------------------------------------------------
// symmetric eigen-decomposition: cyclic Jacobi (accurate; fine for N <= ~150)
// ---------------------------------------------------------------------------------------------

export function eigh(A0, { vectors = true, tol = 1e-12, maxSweeps = 100 } = {}) {
  const n = A0.length;
  const A = A0.map(r => Float64Array.from(r));
  const V = vectors ? eye(n) : null;
  for (let sweep = 0; sweep < maxSweeps; sweep++) {
    let off = 0, tot = 0;
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) { const v = A[i][j] * A[i][j]; tot += v; if (i !== j) off += v; }
    if (off <= tol * tol * tot) break;
    for (let p = 0; p < n - 1; p++) {
      for (let q = p + 1; q < n; q++) {
        const apq = A[p][q];
        if (Math.abs(apq) < 1e-300) continue;
        const theta = (A[q][q] - A[p][p]) / (2 * apq);
        const t = Math.abs(theta) > 1e150 ? 0.5 / theta : (theta >= 0 ? 1 : -1) / (Math.abs(theta) + Math.sqrt(theta * theta + 1));
        const c = 1 / Math.sqrt(t * t + 1), s = t * c;
        for (let k = 0; k < n; k++) { const Ak = A[k], akp = Ak[p], akq = Ak[q]; Ak[p] = c * akp - s * akq; Ak[q] = s * akp + c * akq; }
        const Ap = A[p], Aq = A[q];
        for (let k = 0; k < n; k++) { const apk = Ap[k], aqk = Aq[k]; Ap[k] = c * apk - s * aqk; Aq[k] = s * apk + c * aqk; }
        if (V) for (let k = 0; k < n; k++) { const Vk = V[k], vkp = Vk[p], vkq = Vk[q]; Vk[p] = c * vkp - s * vkq; Vk[q] = s * vkp + c * vkq; }
      }
    }
  }
  const vals = Array.from({ length: n }, (_, i) => A[i][i]);
  const order = vals.map((v, i) => i).sort((a, b) => vals[b] - vals[a]);
  const values = Float64Array.from(order.map(i => vals[i]));
  if (!V) return { values };
  const vecs = zeros(n, n);
  for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) vecs[i][j] = V[i][order[j]];
  return { values, vectors: vecs };
}

// columns flipped so that each component's entries sum to a positive number (Python: pca.sign_convention)
export function signConvention(V, k) {
  const n = V.length;
  for (let j = 0; j < k; j++) {
    let s = 0, absmax = 0, at = 0;
    for (let i = 0; i < n; i++) { s += V[i][j]; if (Math.abs(V[i][j]) > absmax) { absmax = Math.abs(V[i][j]); at = i; } }
    let absum = 0; for (let i = 0; i < n; i++) absum += Math.abs(V[i][j]);
    if (Math.abs(s) < 1e-12 * Math.max(1, absum)) s = V[at][j];
    if (s < 0) for (let i = 0; i < n; i++) V[i][j] = -V[i][j];
  }
  return V;
}

// ---------------------------------------------------------------------------------------------
// PCA
// ---------------------------------------------------------------------------------------------

export function pca(X, { k = 5, standardized = true } = {}) {
  const T = X.length, N = X[0].length;
  let Z, scale;
  if (standardized) { const s = standardize(X); Z = s.Z; scale = s.sd; }
  else { Z = center(X).Xc; scale = new Float64Array(N).fill(1); }
  const S = zeros(N, N);
  for (const r of Z) for (let i = 0; i < N; i++) { const ri = r[i]; if (ri === 0) continue; const Si = S[i]; for (let j = i; j < N; j++) Si[j] += ri * r[j]; }
  for (let i = 0; i < N; i++) for (let j = i; j < N; j++) { S[i][j] /= (T - 1); S[j][i] = S[i][j]; }
  const { values, vectors } = eigh(S);
  const kk = Math.min(k, N);
  signConvention(vectors, kk);
  const eig = values.map(v => Math.max(v, 0));
  const total = eig.reduce((a, b) => a + b, 0);
  const comps = vectors.map(r => r.slice(0, kk));
  const loadings = comps.map(r => r.map((v, j) => v * Math.sqrt(eig[j])));
  const scores = Z.map(r => { const o = new Float64Array(kk); for (let j = 0; j < kk; j++) { let s = 0; for (let i = 0; i < N; i++) s += r[i] * comps[i][j]; o[j] = s; } return o; });
  const diag = Float64Array.from({ length: N }, (_, i) => S[i][i]);
  return { eigenvalues: eig, components: comps, loadings, scores, explained: Array.from(eig.slice(0, kk), v => v / total), k: kk, scale, cov: S, diag, vectorsAll: vectors, T, N };
}

// ---------------------------------------------------------------------------------------------
// number of factors
// ---------------------------------------------------------------------------------------------

export function mpEdge(N, T, sigma2 = 1) { return sigma2 * (1 + Math.sqrt(N / T)) ** 2; }

export function factorCounts(eigs, N, T, kmax = 20) {
  const m = Math.min(N, T);
  const lam = Array.from(eigs.slice(0, m), v => Math.max(v, 0));
  kmax = Math.max(1, Math.min(kmax, lam.length - 2));
  const tail = new Float64Array(lam.length + 1);
  for (let i = lam.length - 1; i >= 0; i--) tail[i] = tail[i + 1] + lam[i];
  const V = k => (k < lam.length ? tail[k] : 0);
  // Marchenko-Pastur and Kaiser
  const edge = mpEdge(N, T);
  const mp = lam.filter(v => v > edge).length;
  const kaiser = lam.filter(v => v > 1).length;
  // Bai-Ng ICp2
  let bnBest = 0, bnVal = Infinity;
  for (let k = 0; k <= kmax; k++) {
    const ic = Math.log(V(k) / N) + k * ((N + T) / (N * T)) * Math.log(Math.min(N, T));
    if (ic < bnVal) { bnVal = ic; bnBest = k; }
  }
  // Ahn-Horenstein eigenvalue ratio with mock eigenvalue
  const mock = V(0) / Math.log(m);
  const mu = [mock, ...lam];
  let erBest = 0, erVal = -Infinity;
  for (let k = 0; k <= kmax; k++) { const r = mu[k] / mu[k + 1]; if (r > erVal) { erVal = r; erBest = k; } }
  return { MP: mp, Kaiser: kaiser, BN_ICp2: bnBest, ER: erBest, edge };
}

// ---------------------------------------------------------------------------------------------
// small SVD (via the eigenvectors of B'B) and varimax
// ---------------------------------------------------------------------------------------------

export function svdSmall(B) {
  const m = B.length, k = B[0].length;
  const BtB = matmul(transpose(B), B);
  const { values, vectors: Vm } = eigh(BtB);
  const s = Array.from(values, v => Math.sqrt(Math.max(v, 0)));
  const U = zeros(m, k);
  for (let j = 0; j < k; j++) {
    if (s[j] <= s[0] * 1e-13) continue;
    for (let i = 0; i < m; i++) { let acc = 0; for (let p = 0; p < k; p++) acc += B[i][p] * Vm[p][j]; U[i][j] = acc / s[j]; }
  }
  return { U, s, V: Vm };
}

export function varimax(L, { normalize = true, tol = 1e-6, maxIter = 500 } = {}) {
  const N = L.length, k = L[0].length;
  if (k < 2) return L.map(r => Float64Array.from(r));
  const h = new Float64Array(N);
  const A = L.map((r, i) => { let s = 0; for (const v of r) s += v * v; h[i] = normalize ? (Math.sqrt(s) || 1) : 1; return r.map(v => v / h[i]); });
  let R = eye(k), crit = 0;
  for (let it = 0; it < maxIter; it++) {
    const Lam = matmul(A, R);
    const colss = new Float64Array(k);
    for (const r of Lam) for (let j = 0; j < k; j++) colss[j] += r[j] * r[j];
    const tmp = Lam.map(r => r.map((v, j) => v * v * v - v * colss[j] / N));
    const B = matmul(transpose(A), tmp);
    const { U, s, V } = svdSmall(B);
    R = matmul(U, transpose(V));
    const nc = s.reduce((a, b) => a + b, 0);
    if (crit !== 0 && nc < crit * (1 + tol)) break;
    crit = nc;
  }
  return matmul(A, R).map((r, i) => r.map(v => v * h[i]));
}

// ---------------------------------------------------------------------------------------------
// regression
// ---------------------------------------------------------------------------------------------

export function cholesky(A) {
  const n = A.length, L = zeros(n, n);
  for (let j = 0; j < n; j++) {
    let d = A[j][j];
    for (let k = 0; k < j; k++) d -= L[j][k] * L[j][k];
    if (!(d > 0)) throw new Error("matrix not positive definite");
    L[j][j] = Math.sqrt(d);
    for (let i = j + 1; i < n; i++) { let s = A[i][j]; for (let k = 0; k < j; k++) s -= L[i][k] * L[j][k]; L[i][j] = s / L[j][j]; }
  }
  return L;
}

export function choSolve(L, b) {
  const n = L.length, y = new Float64Array(n), x = new Float64Array(n);
  for (let i = 0; i < n; i++) { let s = b[i]; for (let k = 0; k < i; k++) s -= L[i][k] * y[k]; y[i] = s / L[i][i]; }
  for (let i = n - 1; i >= 0; i--) { let s = y[i]; for (let k = i + 1; k < n; k++) s -= L[k][i] * x[k]; x[i] = s / L[i][i]; }
  return x;
}

export function invSPD(A) { const L = cholesky(A), n = A.length, out = zeros(n, n); for (let j = 0; j < n; j++) { const e = new Float64Array(n); e[j] = 1; const c = choSolve(L, e); for (let i = 0; i < n; i++) out[i][j] = c[i]; } return out; }

// OLS of y on [1, X] with Newey-West (Bartlett) errors and n/(n-p) correction, as hfd.regression.ols
export function ols(y, X, { hacLags = null, addConst = true } = {}) {
  const n = y.length, K = X[0] ? X[0].length : 0, p = K + (addConst ? 1 : 0);
  const D = X.map(r => (addConst ? Float64Array.from([1, ...r]) : Float64Array.from(r)));
  const XtX = zeros(p, p), Xty = new Float64Array(p);
  for (let t = 0; t < n; t++) { const d = D[t]; for (let i = 0; i < p; i++) { Xty[i] += d[i] * y[t]; for (let j = i; j < p; j++) XtX[i][j] += d[i] * d[j]; } }
  for (let i = 0; i < p; i++) for (let j = 0; j < i; j++) XtX[i][j] = XtX[j][i];
  const L = cholesky(XtX);
  const b = choSolve(L, Xty);
  const u = new Float64Array(n);
  let ssr = 0, ym = 0;
  for (let t = 0; t < n; t++) { u[t] = y[t] - dot(D[t], b); ssr += u[t] * u[t]; ym += y[t]; }
  ym /= n;
  let tss = 0; for (let t = 0; t < n; t++) tss += (y[t] - ym) ** 2;
  const XtXi = invSPD(XtX);
  let cov;
  if (hacLags === null) {
    const s2 = ssr / (n - p);
    cov = XtXi.map(r => r.map(v => v * s2));
  } else {
    const meat = zeros(p, p);
    const g = D.map((d, t) => d.map(v => v * u[t]));
    for (let t = 0; t < n; t++) for (let i = 0; i < p; i++) for (let j = 0; j < p; j++) meat[i][j] += g[t][i] * g[t][j];
    for (let l = 1; l <= hacLags; l++) {
      const w = 1 - l / (hacLags + 1);
      for (let t = l; t < n; t++) for (let i = 0; i < p; i++) for (let j = 0; j < p; j++) { const v = g[t][i] * g[t - l][j]; meat[i][j] += w * v; meat[j][i] += w * v; }
    }
    cov = matmul(matmul(XtXi, meat), XtXi).map(r => r.map(v => v * n / (n - p)));
  }
  const se = Array.from({ length: p }, (_, i) => Math.sqrt(Math.max(cov[i][i], 0)));
  return { params: Array.from(b), se, t: Array.from(b, (v, i) => v / se[i]), resid: u, r2: tss > 0 ? 1 - ssr / tss : 0, n, p };
}

// residuals of every column of Y (T x N) on the same regressors X (T x K), with a constant
export function residualize(Y, X) {
  const T = Y.length, N = Y[0].length, K = X[0].length, p = K + 1;
  const D = X.map(r => Float64Array.from([1, ...r]));
  const XtX = zeros(p, p);
  for (const d of D) for (let i = 0; i < p; i++) for (let j = 0; j < p; j++) XtX[i][j] += d[i] * d[j];
  const L = cholesky(XtX);
  const out = zeros(T, N), r2 = new Float64Array(N);
  for (let c = 0; c < N; c++) {
    const xty = new Float64Array(p); let ym = 0;
    for (let t = 0; t < T; t++) { const v = Y[t][c]; ym += v; for (let i = 0; i < p; i++) xty[i] += D[t][i] * v; }
    ym /= T;
    const b = choSolve(L, xty);
    let ssr = 0, tss = 0;
    for (let t = 0; t < T; t++) { const e = Y[t][c] - dot(D[t], b); out[t][c] = e; ssr += e * e; tss += (Y[t][c] - ym) ** 2; }
    r2[c] = tss > 0 ? 1 - ssr / tss : 0;
  }
  return { resid: out, r2 };
}

// ---------------------------------------------------------------------------------------------
// portfolio risk
// ---------------------------------------------------------------------------------------------

export function entropyBets(c) { const tot = c.reduce((a, b) => a + Math.max(b, 0), 0); let h = 0; for (const v of c) { const p = Math.max(v, 0) / tot; if (p > 0) h -= p * Math.log(p); } return Math.exp(h); }

// variance of portfolio w by principal component of the covariance S (all components), plus top-k shares
export function pcRisk(S, w, k = 5) {
  const { values, vectors } = eigh(S);
  const n = S.length;
  signConvention(vectors, n);
  const c = new Float64Array(n);
  for (let j = 0; j < n; j++) { let f = 0; for (let i = 0; i < n; i++) f += vectors[i][j] * w[i]; c[j] = Math.max(values[j], 0) * f * f; }
  const tot = c.reduce((a, b) => a + b, 0);
  const shares = Array.from(c.slice(0, k), v => v / tot);
  return { total: tot, shares, residualShare: 1 - shares.reduce((a, b) => a + b, 0), enb: entropyBets(Array.from(c)), pc1: c[0] / tot, values, vectors };
}

// Euler decomposition of portfolio variance into factor and specific parts
export function factorRisk(w, B, Omega, d) {
  const N = w.length, K = Omega.length;
  const x = new Float64Array(K);
  for (let k = 0; k < K; k++) for (let i = 0; i < N; i++) x[k] += B[i][k] * w[i];
  const Ox = matvec(Omega, x);
  const byFactor = Array.from(x, (v, k) => v * Ox[k]);
  const fac = byFactor.reduce((a, b) => a + b, 0);
  let spec = 0; for (let i = 0; i < N; i++) spec += w[i] * w[i] * d[i];
  return { exposures: Array.from(x), byFactor, factorVar: fac, specificVar: spec, total: fac + spec };
}

// ---------------------------------------------------------------------------------------------
// rolling analysis
// ---------------------------------------------------------------------------------------------

export function rollingStructure(X, w, window, step, frac = 0.2) {
  const rows = [];
  const N = X[0].length;
  for (let end = window; end <= X.length; end += step) {
    const blk = X.slice(end - window, end);
    const S = covariance(blk);
    const { R } = corrFromCov(S);
    const ev = eigh(R, { vectors: false }).values;
    const tot = ev.reduce((a, b) => a + Math.max(b, 0), 0);
    const nAr = Math.max(1, Math.round(frac * N));
    let ar = 0; for (let j = 0; j < nAr; j++) ar += Math.max(ev[j], 0);
    let mc = 0; for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) if (i !== j) mc += R[i][j];
    const row = { end: end - 1, meanCorr: mc / (N * (N - 1)), pc1: ev[0] / tot, absorption: ar / tot };
    if (w) { const pr = pcRisk(S, w, 1); row.portPC1 = pr.pc1; row.portENB = pr.enb; }
    rows.push(row);
  }
  return rows;
}

export function rollingBetas(y, X, window, step) {
  const out = [];
  for (let end = window; end <= y.length; end += step) {
    try { const r = ols(y.slice(end - window, end), X.slice(end - window, end)); out.push({ end: end - 1, params: r.params }); }
    catch (e) { out.push({ end: end - 1, params: null }); }
  }
  return out;
}

// compound daily returns within calendar months (dates "YYYY-MM-DD", ascending); cols = daily return
// arrays; months with fewer than minDays days are dropped (as scripts/export_web.py monthly_regression)
export function monthlyCompound(dates, cols, minDays = 15) {
  const months = [], values = cols.map(() => []), counts = [];
  let cur = null, acc = null, n = 0;
  const flush = () => { if (cur !== null && n >= minDays) { months.push(cur); acc.forEach((a, k) => values[k].push(a - 1)); counts.push(n); } };
  for (let t = 0; t < dates.length; t++) {
    const m = dates[t].slice(0, 7);
    if (m !== cur) { flush(); cur = m; acc = cols.map(() => 1); n = 0; }
    for (let k = 0; k < cols.length; k++) acc[k] *= 1 + cols[k][t];
    n++;
  }
  flush();
  return { months, values, counts };
}

// ---------------------------------------------------------------------------------------------
// CSV import (subset of hfd.io)
// ---------------------------------------------------------------------------------------------

function splitLine(line, sep) {
  const out = []; let cur = "", q = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') { if (q && line[i + 1] === '"') { cur += '"'; i++; } else q = !q; }
    else if (ch === sep && !q) { out.push(cur); cur = ""; }
    else cur += ch;
  }
  out.push(cur);
  return out.map(s => s.trim());
}

export function parseCSV(text) {
  const lines = text.replace(/\r/g, "").split("\n").filter(l => l.trim().length);
  const head = lines[0];
  const sep = [",", ";", "\t"].sort((a, b) => head.split(b).length - head.split(a).length)[0];
  const header = splitLine(head, sep);
  return { header, rows: lines.slice(1).map(l => splitLine(l, sep)) };
}

function num(s) {
  if (s === undefined || s === null) return NaN;
  let t = String(s).trim().replace(/−/g, "-").replace(/,/g, "");
  const pct = t.endsWith("%");
  if (pct) t = t.slice(0, -1);
  if (t === "" || /^(na|n\/a|nan|null|-)$/i.test(t)) return NaN;
  const v = Number(t);
  return pct ? v / 100 : v;
}

function parseDate(s) { const t = String(s).trim(); if (/^\d{8}$/.test(t)) return `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6, 8)}`; const d = new Date(t); return isNaN(d) ? null : d.toISOString().slice(0, 10); }

export function readReturns(text) {
  const { header, rows } = parseCSV(text);
  const msgs = [];
  const low = header.map(h => h.toLowerCase());
  const aCol = low.findIndex(h => ["asset", "ticker", "symbol", "name", "security", "id"].includes(h));
  const vCol = low.findIndex(h => ["return", "returns", "ret", "r", "price", "close", "adj_close", "adj close", "px", "nav"].includes(h));
  let dates, assets, M;
  if (aCol >= 0 && vCol >= 0 && header.length <= 5) {
    msgs.push("long format detected");
    const dset = new Map(), aset = new Map();
    for (const r of rows) { const d = parseDate(r[0]); if (!d) continue; if (!dset.has(d)) dset.set(d, dset.size); if (!aset.has(r[aCol])) aset.set(r[aCol], aset.size); }
    dates = [...dset.keys()]; assets = [...aset.keys()];
    M = dates.map(() => new Float64Array(assets.length).fill(NaN));
    for (const r of rows) { const d = parseDate(r[0]); if (!d) continue; M[dset.get(d)][aset.get(r[aCol])] = num(r[vCol]); }
  } else {
    assets = header.slice(1);
    const pairs = rows.map(r => [parseDate(r[0]), r]).filter(p => p[0]);
    if (pairs.length < rows.length) msgs.push(`${rows.length - pairs.length} rows with unreadable dates dropped`);
    pairs.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
    dates = pairs.map(p => p[0]);
    M = pairs.map(p => Float64Array.from(assets.map((_, j) => num(p[1][j + 1]))));
  }
  const all = []; for (const r of M) for (const v of r) if (!isNaN(v)) all.push(v);
  if (!all.length) throw new Error("no numeric values found");
  const sorted = [...all].sort((a, b) => a - b), med = sorted[Math.floor(sorted.length / 2)];
  const prices = all.every(v => v > 0) && med > 1.5;
  if (prices) {
    msgs.push("values look like prices: converted to returns");
    const R = [];
    for (let t = 1; t < M.length; t++) R.push(M[t].map((v, j) => v / M[t - 1][j] - 1));
    M = R; dates = dates.slice(1);
  } else {
    const absv = all.map(Math.abs).sort((a, b) => a - b);
    if (absv[Math.floor(absv.length / 2)] > 0.05 && absv[Math.floor(0.99 * (absv.length - 1))] > 1.5) { msgs.push("returns look like percentages: divided by 100"); M = M.map(r => r.map(v => v / 100)); }
  }
  return { dates, assets, M, messages: msgs };
}

export function readHoldings(text) {
  const { header, rows } = parseCSV(text);
  const low = header.map(h => h.toLowerCase());
  const idx = names => low.findIndex(h => names.includes(h));
  const a = Math.max(0, idx(["asset", "ticker", "symbol", "name", "security", "id"]));
  const w = idx(["weight", "weights", "w", "allocation", "pct", "percent", "%"]);
  const v = idx(["value", "market_value", "mv", "amount", "position"]);
  const q = idx(["quantity", "qty", "shares", "units"]), p = idx(["price", "last", "close", "px"]);
  const g = idx(["sector", "industry", "group", "gics", "asset_class"]);
  const msgs = [];
  let out = rows.map(r => ({ asset: r[a], weight: w >= 0 ? num(r[w]) : v >= 0 ? num(r[v]) : q >= 0 && p >= 0 ? num(r[q]) * num(r[p]) : 1, group: g >= 0 ? r[g] : "" })).filter(h => h.asset && !isNaN(h.weight));
  const s = out.reduce((acc, h) => acc + h.weight, 0);
  if (w >= 0 && s > 50 && s < 150) msgs.push("weights read as percentages");
  if (Math.abs(s - 1) > 0.01) msgs.push(`weights summed to ${s.toFixed(4)}; rescaled to 1`);
  out = out.map(h => ({ ...h, weight: h.weight / s }));
  return { holdings: out, messages: msgs };
}
