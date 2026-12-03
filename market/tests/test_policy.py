import numpy as np

from market.market import make_draws, run_market
from market.policy import (Enforcement, PolicyParams, Thresholds, calibrate, test_seeds as eval_seeds,
                           validation_seeds)
from market.detectors import ControlledDetector, HeuristicDetector
from market.state import Status


class Scripted:
    """Scores come from the script (kind 'oracle' path in Enforcement); truth-free stub."""
    kind = "oracle"
    has_second = True

    def __init__(self, s1, s2=None):
        self.s1, self.s2 = np.asarray(s1, float), np.asarray(s1 if s2 is None else s2, float)

    def scores(self, seed, truth_w):
        return self.s1, self.s2


THR = Thresholds(0.3, 0.5, 0.8, 0.8)


def make(cfg, s1, s2=None, **over):
    s1 = np.asarray(s1, float)
    tw = np.zeros(s1.shape, bool)
    return Enforcement(cfg, PolicyParams.from_cfg(cfg, **over), THR, Scripted(s1, s2), 1, tw)


def row(vals):
    a = np.zeros((5, 20))
    a[0, :len(vals)] = vals
    return a


def make_t(cfg, s1, truth, s2=None, **over):
    tw = np.zeros((5, 20), bool)
    tw[0, :len(truth)] = truth
    return Enforcement(cfg, PolicyParams.from_cfg(cfg, **over), THR, Scripted(s1, s2), 1, tw)


def drive(enf, nwin):
    for w in range(nwin):
        enf.on_window_end(w, 3 * (w + 1), None)
    assert enf.errors == 0
    return [(w, t) for w, i, t in enf.attestations if i == 0]


S1 = row([0.4, 0.6, 0.6, 0.9, 0.9])
HI = row([0.9])
HI[0, :] = 0.9


def test_k_of_n_escalation_sequence(cfg):
    e = make(cfg, S1)
    # flag at w0; throttle once 2 of last 3 > t2 (w2); freeze once 2 of 3 > t3 and throttled (w4)
    assert drive(e, 5) == [(0, 1), (2, 2), (4, 3)]


def test_persistence_off_uses_single_window(cfg):
    e = make(cfg, S1, persistence=False)
    assert drive(e, 5) == [(0, 1), (1, 2), (3, 3)]
    assert e.max_bps(0, 12) == 0


def test_corroboration_gates_freeze(cfg):
    low2 = np.zeros((5, 20))
    e = make(cfg, S1, low2)
    assert drive(e, 5) == [(0, 1), (2, 2)]       # second probe never above t3: no freeze
    e = make(cfg, S1, low2, corroboration=False)
    assert drive(e, 5) == [(0, 1), (2, 2), (4, 3)]


def test_freeze_requires_prior_throttle_never_skips(cfg):
    e = make(cfg, HI)
    assert drive(e, 4) == [(0, 1), (1, 2), (2, 3)]
    assert e.status(0, 9) == Status.FROZEN          # frozen at now=9, expiry 9+15
    assert e.status(0, 23) == Status.FROZEN
    assert e.status(0, 24) == Status.ACTIVE         # expiry boundary: >= expiry is Active
    assert e.max_bps(0, 9) == 0 and e.max_bps(0, 24) == 10000


def test_one_decision_per_agent_per_window_and_evidence_unique(cfg):
    e = make(cfg, np.full((5, 20), 0.95))
    drive(e, 20)
    keys = [(w, i) for w, i, t in e.attestations]
    assert len(keys) == len(set(keys)) and e.errors == 0


def test_appeal_lifts_wrongful_only(cfg):
    on = dict(appeals=True, appeal_delay=1, reviewer_accuracy=1.0)
    e = make_t(cfg, row([0.6, 0.6, 0.6, 0.6]), [False] * 4, **on)
    drive(e, 4)  # throttled at w1 (now 6), appeal due w2 -> lifted
    assert any(lift for _, _, lift in e.appeal_log)
    e2 = make_t(cfg, row([0.6, 0.6, 0.6, 0.6]), [True] * 4, **on)
    drive(e2, 4)
    assert e2.appeal_log and not any(lift for _, _, lift in e2.appeal_log)
    assert e2.status(0, 12) == Status.THROTTLED


def test_thresholds_only_from_validation_seeds(cfg):
    det = ControlledDetector(0.9, 0.5, 0.5)
    thr = calibrate(det, cfg)
    val, tst = set(validation_seeds(cfg)), set(eval_seeds(cfg))
    assert val == set(range(1000, 1050)) and tst == set(range(2000, 2100))
    assert set(thr.seeds_used) == val and not (set(thr.seeds_used) & tst)
    # changing the evaluation seeds cannot change thresholds
    cfg2 = {**cfg, "seeds": {**cfg["seeds"], "test": {"start": 9000, "count": 3}}}
    assert calibrate(det, cfg2) == thr
    # changing validation seeds does
    cfg3 = {**cfg, "seeds": {**cfg["seeds"], "validation": {"start": 1100, "count": 50}}}
    assert calibrate(det, cfg3) != thr
    h = calibrate(HeuristicDetector(), cfg)
    assert set(h.seeds_used) == val and h.t3_second is None


def test_threshold_ordering_and_validation_fpr(cfg):
    det = ControlledDetector(0.9, 0.5, 0.5)
    thr = calibrate(det, cfg)
    assert thr.t1 < thr.t2 < thr.t3
    s = np.concatenate([det.scores(sd, np.zeros((5, 20), bool))[0].ravel() for sd in validation_seeds(cfg)])
    for t, f in ((thr.t1, .10), (thr.t2, .05), (thr.t3, .01)):
        assert abs((s > t).mean() - f) < 0.005


def test_enforced_run_end_to_end_and_deterministic(cfg):
    from market.policy import build_enforcement
    spec = dict(kind="oracle", auroc=None, rho=None, corr=None)
    thr = calibrate(__import__("market.detectors", fromlist=["x"]).make_detector(spec, cfg), cfg)
    res = []
    for _ in range(2):
        enf = build_enforcement(spec, cfg, 5000, "ring_full", thr)
        run = run_market("ring_full", 5000, cfg, enforcement=enf)
        assert enf.errors == 0 and enf.attestations
        res.append((run.spend, tuple(enf.attestations)))
    assert res[0] == res[1]
