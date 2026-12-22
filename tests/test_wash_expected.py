"""The fast version of the slow step of the co-trading test gives the numbers of the formula."""

import numpy as np
from scipy.sparse import random

from undercurrent.wash import run


def _plain(mat, market, ui, vi):
    """mu = sum over markets of 1 - exp(-sum over the market's days of x_u x_v), written out."""
    dense, out = mat.toarray(), []
    for u, v in zip(ui, vi, strict=True):
        lam = np.bincount(market, weights=dense[u] * dense[v])
        out.append(max(float((-np.expm1(-lam)).sum()), 1e-9))
    return np.array(out)


def test_forked_workers_and_the_plain_formula_agree(monkeypatch):
    monkeypatch.setattr(run, "UNIT_COST", 500)  # also cut the pairs of one busy wallet
    rng = np.random.default_rng(0)
    mat = random(1500, 400, density=0.05, format="lil", random_state=0)
    mat[7] = rng.random(400)  # one very busy wallet
    mat[8] = 0.0  # one without any trade
    mat = mat.tocsr()
    market = np.sort(rng.integers(0, 50, 400))
    ui, vi = rng.integers(0, 1500, 6000), rng.integers(0, 1500, 6000)
    ui[:300], vi[300:600], ui[600:610] = 7, 7, 8
    want = _plain(mat, market, ui, vi)
    assert (want > 1e-6).mean() > 0.5
    np.testing.assert_allclose(run.expected_markets(mat, market, ui, vi, workers=3), want,
                               rtol=1e-12)
    # a small input runs without workers
    np.testing.assert_allclose(run.expected_markets(mat, market, ui[:50], vi[:50]), want[:50],
                               rtol=1e-12)
