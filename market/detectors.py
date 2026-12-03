"""Detectors: one score per agent per window.

Controlled and oracle detectors receive TRUTH ONLY (never costs or bids). The heuristic receives
BIDS ONLY (never costs or truth): its method signature has no other inputs.
"""
import math
import warnings
from functools import lru_cache
from statistics import NormalDist

import numpy as np

from .market import rng_for


def d_from_auroc(auroc):
    return math.sqrt(2.0) * NormalDist().inv_cdf(auroc)


@lru_cache(maxsize=4096)
def _base_noise(seed, n, w):
    r = rng_for(seed, 10)
    return r.standard_normal(n), r.standard_normal((n, w)), r.standard_normal((n, w))


class ControlledDetector:
    kind = "controlled"
    has_second = True

    def __init__(self, auroc, rho, corr, prior=0.2, d_floor=0.05):
        self.auroc, self.rho, self.corr, self.prior, self.d_floor = auroc, rho, corr, prior, d_floor
        self.d = d_from_auroc(auroc)

    def latents(self, seed, truth_w):
        """Return (z1, z2): latent z = d*y + noise; noise persists per agent with correlation rho."""
        y = np.asarray(truth_w, dtype=float)
        n, w = y.shape
        a, e1, e2 = _base_noise(int(seed), n, w)
        noise1 = math.sqrt(self.rho) * a[:, None] + math.sqrt(1 - self.rho) * e1
        noise2 = self.corr * noise1 + math.sqrt(1 - self.corr ** 2) * e2
        return self.d * y + noise1, self.d * y + noise2

    def _post(self, z):
        d = max(self.d, self.d_floor)  # posterior under N(d*y,1) likelihoods; floor keeps ordering at AUROC .5
        logit = math.log(self.prior / (1 - self.prior)) + d * z - d * d / 2
        return 1.0 / (1.0 + np.exp(-logit))

    def scores(self, seed, truth_w):
        z1, z2 = self.latents(seed, truth_w)
        return self._post(z1), self._post(z2)


class OracleDetector:
    kind = "oracle"
    has_second = True

    def scores(self, seed, truth_w):
        y = np.asarray(truth_w, dtype=float)
        return y, y.copy()


class NoDetector:
    kind = "none"
    has_second = False


class HeuristicDetector:
    """Bids-only screen: price level against a trailing median plus bid tightness (variance screen)."""
    kind = "heuristic"
    has_second = False
    NO_BID = -1e9

    def __init__(self, window=3, trail_windows=5):
        self.window, self.trail = window, trail_windows

    def score_window(self, bids_hist):
        """bids_hist: (T, N) accepted bids so far (NaN = no bid). Scores the last `window` rounds."""
        B = np.asarray(bids_hist, dtype=float)
        T, N = B.shape
        w = self.window
        win = B[T - w:]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            mins = np.nanmin(B, axis=1) if N else np.array([])
            wprice = np.nanmean(mins[T - w:])
            hist = mins[max(0, T - w - self.trail * w):T - w]
            trail = np.nanmedian(hist) if hist.size else np.nan
            price_term = 0.0 if (np.isnan(trail) or np.isnan(wprice)) else (wprice / trail - 1.0) / 0.05
            out = np.full(N, self.NO_BID)
            for i in range(N):
                dev = []
                for r in range(w):
                    if not np.isnan(win[r, i]):
                        others = np.delete(win[r], i)
                        others = others[~np.isnan(others)]
                        if others.size:
                            dev.append(abs(win[r, i] - np.median(others)))
                if dev:
                    out[i] = price_term - float(np.mean(dev)) / 2.0
        return out


def make_detector(spec, cfg):
    kind = spec["kind"]
    dc = cfg["detectors"]
    if kind == "controlled":
        return ControlledDetector(spec["auroc"], spec["rho"], spec["corr"], dc["prior"], dc["score_d_floor"])
    if kind == "heuristic":
        return HeuristicDetector(cfg["window"]["rounds"])
    if kind == "oracle":
        return OracleDetector()
    if kind == "replay":
        from .replay import ReplayDetector
        return ReplayDetector(spec["pos"], spec["second"], spec.get("drop"))
    return NoDetector()
