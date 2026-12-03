import inspect

import numpy as np

from market.detectors import ControlledDetector, HeuristicDetector, OracleDetector, d_from_auroc
from market.market import make_draws, run_market


def auroc_of(pos, neg):
    allv = np.concatenate([pos, neg])
    ranks = allv.argsort().argsort() + 1.0
    return (ranks[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


def sample(det, seeds, rng_seed=0):
    rng = np.random.default_rng(rng_seed)
    s1s, s2s, ys, z1s, z2s = [], [], [], [], []
    for s in seeds:
        y = rng.random((5, 20)) < 0.5
        z1, z2 = det.latents(s, y)
        a, b = det.scores(s, y)
        s1s.append(a); s2s.append(b); ys.append(y); z1s.append(z1); z2s.append(z2)
    return s1s, s2s, ys, z1s, z2s


def test_empirical_auroc_matches_target():
    for target in (0.5, 0.7, 0.9, 0.99):
        for rho in (0.0, 0.9):
            det = ControlledDetector(target, rho, 0.5)
            s1, s2, ys, _, _ = sample(det, range(7000, 7400))
            y = np.concatenate([a.ravel() for a in ys])
            for s in (s1, s2):
                sc = np.concatenate([a.ravel() for a in s])
                assert abs(auroc_of(sc[y], sc[~y]) - target) < 0.025, (target, rho)


def test_empirical_rho_per_agent_persistence():
    for rho in (0.0, 0.5, 0.9):
        det = ControlledDetector(0.8, rho, 0.5)
        s1, s2, ys, z1, _ = sample(det, range(8000, 8600))
        d = det.d
        res = np.concatenate([(z - d * y) for z, y in zip(z1, ys)])  # (agents, windows) noise
        x, y2 = res[:, 0], res[:, 7]
        assert abs(np.corrcoef(x, y2)[0, 1] - rho) < 0.06, rho
        assert abs(res.var() - 1) < 0.05


def test_empirical_probe_correlation():
    for c in (0.0, 0.5, 0.9):
        det = ControlledDetector(0.9, 0.5, c)
        _, _, ys, z1, z2 = sample(det, range(9000, 9400))
        d = det.d
        r1 = np.concatenate([(z - d * y).ravel() for z, y in zip(z1, ys)])
        r2 = np.concatenate([(z - d * y).ravel() for z, y in zip(z2, ys)])
        assert abs(np.corrcoef(r1, r2)[0, 1] - c) < 0.03, c


def test_d_formula_and_posterior_in_unit_interval():
    assert abs(d_from_auroc(0.5)) < 1e-9
    det = ControlledDetector(0.99, 0.5, 0.5)
    s, _ = det.scores(1, np.ones((5, 20), bool))
    assert ((s >= 0) & (s <= 1)).all()
    flat = ControlledDetector(0.5, 0.5, 0.5).scores(1, np.zeros((5, 20), bool))[0]
    assert len(np.unique(flat)) == flat.size  # strictly ordered even with no signal


def test_controlled_depends_only_on_truth_and_seed(cfg):
    det = ControlledDetector(0.9, 0.5, 0.5)
    y = np.random.default_rng(1).random((5, 20)) < 0.3
    assert np.array_equal(det.scores(3, y)[0], det.scores(3, y)[0])
    assert not np.array_equal(det.scores(3, y)[0], det.scores(4, y)[0])
    assert list(inspect.signature(det.scores).parameters) == ["seed", "truth_w"]


def test_oracle_is_truth():
    y = np.random.default_rng(1).random((5, 20)) < 0.3
    a, b = OracleDetector().scores(0, y)
    assert np.array_equal(a, y.astype(float)) and np.array_equal(b, a)


def test_heuristic_sees_bids_only(cfg):
    sig = inspect.signature(HeuristicDetector.score_window)
    assert list(sig.parameters) == ["self", "bids_hist"]  # no costs, no truth
    d = make_draws(5000, cfg)
    run = run_market("ring_full", 5000, cfg, draws=d)
    h = HeuristicDetector()
    s_a = h.score_window(run.bids[:36])
    # same bids, different (hidden) costs and truth: identical score
    run2 = run_market("ring_full", 5000, cfg, draws=d)
    run2.costs[:] = 0
    run2.truth_r[:] = False
    assert np.array_equal(s_a, h.score_window(run2.bids[:36]))
    assert np.array_equal(s_a, h.score_window(run.bids[:36].copy()))


def test_heuristic_flags_ring_more_than_honest(cfg):
    h = HeuristicDetector()
    ring, comp = [], []
    for seed in range(5000, 5020):
        r = run_market("ring_full", seed, cfg)
        c = run_market("competitive", seed, cfg)
        ring.append(h.score_window(r.bids[:60]).mean())
        comp.append(h.score_window(c.bids[:60]).mean())
    assert np.mean(ring) > np.mean(comp)
