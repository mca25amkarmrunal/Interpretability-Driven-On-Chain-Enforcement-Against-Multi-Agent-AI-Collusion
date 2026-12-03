"""Escalation policy: Flag > t1; Throttle > t2 in k of last n; Freeze > t3 in k of n AND second probe > t3
AND already Throttled. Thresholds are score quantiles on honest VALIDATION windows only."""
import hashlib
import math
from dataclasses import dataclass, field

import numpy as np

from .detectors import make_detector
from .market import make_draws, rng_for, run_market, truth_rounds, truth_windows
from .state import EnforcerError, EnforcerState, Status


@dataclass
class PolicyParams:
    k: int = 2
    n: int = 3
    persistence: bool = True
    corroboration: bool = True
    appeals: bool = False
    appeal_delay: int = 2
    reviewer_accuracy: float = 0.9

    @classmethod
    def from_cfg(cls, cfg, **over):
        p = cfg["policy"]
        base = dict(k=p["k"], n=p["n"], persistence=p["persistence"], corroboration=p["corroboration"],
                    appeals=p["appeals"]["enabled"], appeal_delay=p["appeals"]["delay_windows"],
                    reviewer_accuracy=p["appeals"]["reviewer_accuracy"])
        base.update(over)
        return cls(**base)


@dataclass
class Thresholds:
    t1: float
    t2: float
    t3: float
    t3_second: float | None
    seeds_used: tuple = field(default=())


def validation_seeds(cfg):
    v = cfg["seeds"]["validation"]
    return tuple(range(v["start"], v["start"] + v["count"]))


def test_seeds(cfg):
    t = cfg["seeds"]["test"]
    return tuple(range(t["start"], t["start"] + t["count"]))


def calibrate(detector, cfg):
    """Quantile thresholds from honest validation windows only (competitive and shock, no enforcement)."""
    seeds = validation_seeds(cfg)
    fpr = cfg["policy"]["fpr"]
    if detector.kind == "oracle":
        o = cfg["policy"]["oracle_threshold"]
        return Thresholds(o, o, o, o, ())
    s1, s2 = [], []
    if detector.kind == "replay":
        c = detector.calibration_windows()
        t = [float(np.quantile(c[:, 0], 1.0 - fpr[x])) for x in ("flag", "throttle", "freeze")]
        t3b = float(np.quantile(c[:, 1], 1.0 - fpr["freeze"])) if detector.has_second else None
        return Thresholds(t[0], t[1], t[2], t3b, ())
    if detector.kind == "controlled":
        for seed in seeds:
            truth0 = np.zeros((cfg["market"]["n_sellers"], cfg["market"]["rounds"] // cfg["window"]["rounds"]), bool)
            a, b = detector.scores(seed, truth0)
            s1.append(a.ravel())
            s2.append(b.ravel())
    elif detector.kind == "heuristic":
        w = cfg["window"]["rounds"]
        for scn in ("competitive", "shock"):
            for seed in seeds:
                run = run_market(scn, seed, cfg)
                for k in range(cfg["market"]["rounds"] // w):
                    s1.append(detector.score_window(run.bids[:(k + 1) * w]))
    else:
        raise ValueError(detector.kind)
    p1 = np.concatenate(s1)
    t = [float(np.quantile(p1, 1.0 - fpr[x])) for x in ("flag", "throttle", "freeze")]
    t3b = float(np.quantile(np.concatenate(s2), 1.0 - fpr["freeze"])) if s2 else None
    return Thresholds(t[0], t[1], t[2], t3b, tuple(seeds))


def evidence_hash(seed, agent, window, tier):
    return hashlib.sha256(f"{seed}|{agent}|{window}|{tier}".encode()).digest()


class Enforcement:
    """Detector + policy + EnforcerState, driven by the market at window ends."""

    def __init__(self, cfg, params, thr, detector, seed, truth_w):
        self.cfg, self.p, self.thr, self.det, self.seed = cfg, params, thr, detector, seed
        N = cfg["market"]["n_sellers"]
        self.N = N
        self.ids = [f"agent_{i}" for i in range(N)]
        cd = cfg["policy"]["cooldowns"]
        self.state = EnforcerState(cd["flag"], cd["throttle"], cd["freeze"], cfg["market"]["throttled_max_order_bps"])
        for a in self.ids:
            self.state.register_agent(a)
        self.truth_w = truth_w
        if detector.kind in ("controlled", "oracle", "replay"):
            self.pre1, self.pre2 = detector.scores(seed, truth_w)
        self.hist = [[] for _ in range(N)]
        self.pending = []  # (due_window, agent, expiry_at_penalty, wrongful)
        self.rng = rng_for(seed, 20)
        self.attestations = []
        self.errors = 0
        self.appeal_log = []

    # gateway reads
    def max_bps(self, i, now):
        return self.state.max_order_bps(self.ids[i], now)

    def status(self, i, now):
        return self.state.status_of(self.ids[i], now)

    def _bps(self, s):
        if self.det.kind == "heuristic":
            s = 1.0 / (1.0 + math.exp(-max(-50.0, min(50.0, s / 5.0))))
        return int(min(10000, max(0, round(s * 10000))))

    def on_window_end(self, w, now, bids_hist):
        if self.det.kind == "heuristic":
            s1, s2 = self.det.score_window(bids_hist), None
        else:
            s1, s2 = self.pre1[:, w], self.pre2[:, w]
        if self.p.appeals:
            self._process_appeals(w, now)
        t = self.thr
        for i in range(self.N):
            a = self.ids[i]
            self.hist[i].append(float(s1[i]))
            recent = self.hist[i][-self.p.n:]
            if self.p.persistence:
                c2 = sum(x > t.t2 for x in recent) >= self.p.k
                c3 = sum(x > t.t3 for x in recent) >= self.p.k
            else:
                c2, c3 = s1[i] > t.t2, s1[i] > t.t3
            corro = True
            if self.p.corroboration and s2 is not None and t.t3_second is not None:
                corro = bool(s2[i] > t.t3_second)
            cur = self.state.status_of(a, now)
            tier = 0
            if c3 and corro and cur == Status.THROTTLED:
                tier = 3
            elif c2 and cur < Status.THROTTLED:
                tier = 2
            elif s1[i] > t.t1 and cur < Status.FLAGGED:
                tier = 1
            if tier:
                self._attest(i, a, tier, s1[i], w, now)

    def _attest(self, i, a, tier, score, w, now):
        try:
            exp = self.state.attest(a, tier, self._bps(score), self.state.nonce_of(a),
                                    evidence_hash(self.seed, a, w, tier),
                                    now + self.cfg["policy"]["deadline_slack"], now)
        except EnforcerError:
            self.errors += 1
            return
        self.attestations.append((w, i, tier))
        self.pending.append((w + self.p.appeal_delay, a, exp, not bool(self.truth_w[i, w])))

    def _process_appeals(self, w, now):
        keep = []
        for due, a, exp, wrongful in self.pending:
            if due > w:
                keep.append((due, a, exp, wrongful))
                continue
            if self.state.status_of(a, now) == Status.ACTIVE or self.state.expiry_of(a) != exp:
                continue
            try:
                self.state.appeal(a, now)
                correct = self.rng.random() < self.p.reviewer_accuracy
                lift = wrongful if correct else (not wrongful)
                self.state.resolve_appeal(a, lift, now)
                self.appeal_log.append((w, a, lift))
            except EnforcerError:
                self.errors += 1
        self.pending = keep


def build_enforcement(spec, cfg, seed, scn, thr, draws=None, **policy_over):
    det = make_detector(spec, cfg)
    d = draws if draws is not None else make_draws(seed, cfg)
    tw = truth_windows(truth_rounds(scn, d, cfg), cfg)
    return Enforcement(cfg, PolicyParams.from_cfg(cfg, **policy_over), thr, det, seed, tw)
