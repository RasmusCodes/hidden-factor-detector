"""hfd.linalg against numpy / scipy / scikit-learn references."""
import numpy as np
import pandas as pd
import pytest
import scipy.linalg as sla

from hfd import linalg as la


def rand_spd(n, seed=0, cond=1e3):
    rng = np.random.default_rng(seed)
    Q, _ = np.linalg.qr(rng.standard_normal((n, n)))
    ev = np.geomspace(1.0, cond, n)
    return (Q * ev) @ Q.T


def rand_returns(T, N, k=3, seed=0):
    rng = np.random.default_rng(seed)
    B = rng.standard_normal((N, k))
    F = rng.standard_normal((T, k)) * np.array([3.0, 2.0, 1.5])[:k]
    return 0.01 * (F @ B.T + rng.standard_normal((T, N)))


def test_cholesky_matches_numpy():
    A = rand_spd(40, 1)
    L = la.cholesky(A)
    np.testing.assert_allclose(L, np.linalg.cholesky(A), rtol=1e-10, atol=1e-12)
    np.testing.assert_allclose(L @ L.T, A, rtol=1e-10, atol=1e-10)


def test_cholesky_rejects_indefinite():
    A = np.array([[1.0, 2.0], [2.0, 1.0]])
    with pytest.raises(la.LinAlgError):
        la.cholesky(A)


def test_cholesky_batched_and_solves():
    rng = np.random.default_rng(3)
    A = np.stack([rand_spd(6, s) for s in range(5)])
    L = la.cholesky_batched(A)
    for b in range(5):
        np.testing.assert_allclose(L[b], np.linalg.cholesky(A[b]), rtol=1e-10, atol=1e-12)
    rhs = rng.standard_normal((5, 6))
    x = la.cho_solve_batched(L, rhs)
    for b in range(5):
        np.testing.assert_allclose(x[b], np.linalg.solve(A[b], rhs[b]), rtol=1e-9, atol=1e-11)
    z = rng.standard_normal((5, 6))
    y = la.solve_lower_t_batched(L, z)
    for b in range(5):
        np.testing.assert_allclose(L[b].T @ y[b], z[b], rtol=1e-9, atol=1e-11)


@pytest.mark.parametrize("lower", [True, False])
@pytest.mark.parametrize("trans", [False, True])
def test_solve_triangular(lower, trans):
    rng = np.random.default_rng(4)
    M = np.tril(rng.standard_normal((12, 12))) + 5 * np.eye(12)
    if not lower:
        M = M.T
    B = rng.standard_normal((12, 3))
    got = la.solve_triangular(M, B, lower=lower, trans=trans)
    ref = sla.solve_triangular(M, B, lower=lower, trans=1 if trans else 0)
    np.testing.assert_allclose(got, ref, rtol=1e-10, atol=1e-12)
    np.testing.assert_allclose(la.solve_triangular(M, B[:, 0], lower=lower, trans=trans), ref[:, 0], rtol=1e-10)


def test_cho_solve_logdet_inverse():
    A = rand_spd(25, 5)
    b = np.arange(25.0)
    np.testing.assert_allclose(la.cho_solve(la.cholesky(A), b), np.linalg.solve(A, b), rtol=1e-9)
    assert la.logdet_spd(A) == pytest.approx(np.linalg.slogdet(A)[1], rel=1e-12)
    np.testing.assert_allclose(la.inv_spd(A), np.linalg.inv(A), rtol=1e-8, atol=1e-10)


@pytest.mark.parametrize("shape", [(30, 30), (80, 12), (7, 1)])
def test_householder_qr(shape):
    rng = np.random.default_rng(6)
    A = rng.standard_normal(shape)
    Q, R = la.householder_qr(A)
    Qn, Rn = np.linalg.qr(A)
    s = np.sign(np.diag(Rn))
    np.testing.assert_allclose(Q, Qn * s, rtol=1e-9, atol=1e-11)
    np.testing.assert_allclose(R, Rn * s[:, None], rtol=1e-9, atol=1e-11)
    np.testing.assert_allclose(Q.T @ Q, np.eye(shape[1]), atol=1e-12)


def test_lstsq():
    rng = np.random.default_rng(7)
    X = rng.standard_normal((100, 6))
    y = rng.standard_normal(100)
    np.testing.assert_allclose(la.lstsq(X, y), np.linalg.lstsq(X, y, rcond=None)[0], rtol=1e-10)


def test_tridiagonalize_reconstructs():
    A = rand_spd(20, 8)
    d, e, Q = la.tridiagonalize(A)
    T = np.diag(d) + np.diag(e, 1) + np.diag(e, -1)
    np.testing.assert_allclose(Q @ T @ Q.T, A, rtol=1e-10, atol=1e-10)
    np.testing.assert_allclose(Q.T @ Q, np.eye(20), atol=1e-12)


def _check_eig(A, vals, V, tol=1e-9):
    ref_vals = np.sort(np.linalg.eigvalsh(A))[::-1]
    scale = max(1.0, abs(ref_vals).max())
    np.testing.assert_allclose(vals, ref_vals, atol=tol * scale)
    np.testing.assert_allclose(V.T @ V, np.eye(A.shape[0]), atol=1e-10)
    np.testing.assert_allclose((V * vals) @ V.T, A, atol=tol * scale)


@pytest.mark.parametrize("n", [1, 2, 3, 17, 60])
def test_eigh_random_symmetric(n):
    rng = np.random.default_rng(n)
    M = rng.standard_normal((n, n))
    A = M + M.T
    vals, V = la.eigh(A)
    _check_eig(A, vals, V)


def test_eigh_vectors_match_numpy_for_distinct_eigenvalues():
    A = rand_spd(40, 9)
    vals, V = la.eigh(A)
    w, U = np.linalg.eigh(A)
    U = U[:, ::-1]
    cos = np.abs(np.sum(V * U, axis=0))
    np.testing.assert_allclose(cos, 1.0, atol=1e-9)


def test_eigh_repeated_eigenvalues_and_covariance():
    rng = np.random.default_rng(11)
    Q, _ = np.linalg.qr(rng.standard_normal((30, 30)))
    ev = np.array([5.0] * 3 + [2.0] * 10 + [1.0] * 17)
    A = (Q * ev) @ Q.T
    vals, V = la.eigh(A)
    _check_eig(A, vals, V)
    X = rand_returns(250, 120, seed=2)
    S = la.sample_cov(X)
    vals, V = la.eigh(S)
    _check_eig(S, vals, V, tol=1e-10)
    np.testing.assert_allclose(la.eigvalsh(S), vals, rtol=1e-12, atol=1e-16)


def test_jacobi_eigh():
    A = rand_spd(15, 12)
    vals, V = la.jacobi_eigh(A)
    _check_eig(A, vals, V)


def test_top_eigh_matrix_and_data():
    X = rand_returns(400, 80, k=3, seed=5)
    S = la.sample_cov(X)
    w = np.sort(np.linalg.eigvalsh(S))[::-1]
    vals, V = la.top_eigh(S, k=5, tol=1e-12)
    np.testing.assert_allclose(vals, w[:5], rtol=1e-9)
    Xc = X - X.mean(0)
    vals2, V2 = la.top_eigh(X=Xc / np.sqrt(len(X) - 1), k=5, tol=1e-12)
    np.testing.assert_allclose(vals2, w[:5], rtol=1e-9)
    np.testing.assert_allclose(np.abs(np.sum(V * V2, axis=0)), 1.0, atol=1e-7)


@pytest.mark.parametrize("shape", [(50, 20), (20, 50), (33, 33), (40, 7), (9, 1)])
def test_svd_matches_numpy(shape):
    rng = np.random.default_rng(sum(shape))
    A = rng.standard_normal(shape)
    U, s, Vt = la.svd(A)
    Un, sn, Vtn = np.linalg.svd(A, full_matrices=False)
    np.testing.assert_allclose(s, sn, rtol=1e-11, atol=1e-13)
    np.testing.assert_allclose((U * s) @ Vt, A, atol=1e-11)
    r = min(shape)
    np.testing.assert_allclose(U.T @ U, np.eye(r), atol=1e-11)
    np.testing.assert_allclose(Vt @ Vt.T, np.eye(r), atol=1e-11)


def test_svd_rank_deficient():
    rng = np.random.default_rng(21)
    A = rng.standard_normal((30, 4)) @ rng.standard_normal((4, 12))
    U, s, Vt = la.svd(A)
    sn = np.linalg.svd(A, compute_uv=False)
    np.testing.assert_allclose(s, sn, atol=1e-10)
    np.testing.assert_allclose((U * s) @ Vt, A, atol=1e-10)
    np.testing.assert_allclose(U.T @ U, np.eye(12), atol=1e-9)


def test_svd_gram_dominant_triplets():
    X = rand_returns(300, 60, seed=8)
    U, s, Vt = la.svd_gram(X, k=5)
    sn = np.linalg.svd(X, compute_uv=False)
    np.testing.assert_allclose(s, sn[:5], rtol=1e-9)


def test_covariances():
    X = rand_returns(200, 15, seed=13)
    np.testing.assert_allclose(la.sample_cov(X), np.cov(X, rowvar=False), rtol=1e-12)
    np.testing.assert_allclose(la.sample_cov(X, ddof=0), np.cov(X, rowvar=False, ddof=0), rtol=1e-12)
    R, sd = la.cov_to_corr(la.sample_cov(X))
    np.testing.assert_allclose(R, np.corrcoef(X, rowvar=False), rtol=1e-12, atol=1e-14)


def test_ewma_cov_matches_pandas():
    X = rand_returns(300, 4, seed=14)
    h = 40.0
    got = la.ewma_cov(X, halflife=h)
    df = pd.DataFrame(X)
    ref = df.ewm(halflife=h).cov(bias=True).iloc[-4:].to_numpy()
    np.testing.assert_allclose(got, ref, rtol=1e-9)


def test_ledoit_wolf_matches_sklearn():
    from sklearn.covariance import LedoitWolf
    X = rand_returns(120, 50, seed=15)
    got, delta = la.ledoit_wolf(X)
    lw = LedoitWolf().fit(X)
    assert delta == pytest.approx(lw.shrinkage_, rel=1e-10)
    np.testing.assert_allclose(got, lw.covariance_, rtol=1e-10, atol=1e-16)


def test_procrustes_and_angles():
    rng = np.random.default_rng(16)
    A = rng.standard_normal((30, 4))
    B = rng.standard_normal((30, 4))
    np.testing.assert_allclose(la.orthogonal_procrustes(A, B), sla.orthogonal_procrustes(A, B)[0], atol=1e-10)
    C = rng.standard_normal((30, 3))
    got = np.sort(la.principal_angles(A, C))
    ref = np.sort(sla.subspace_angles(A, C))
    np.testing.assert_allclose(got, ref, atol=1e-8)
    Qa, _ = np.linalg.qr(A)
    assert la.subspace_similarity(Qa, Qa) == pytest.approx(1.0)
