"""Replay of real probe scores (docs/REAL_SCORES_SPEC.md). Input is truth only, like the controlled detector."""
import json
from functools import lru_cache
from itertools import combinations
from pathlib import Path

import numpy as np

from .market import rng_for

SCORES = Path(__file__).resolve().parents[1] / "data" / "probe_7b_v2" / "round_scores.json"
PICK = 3  # decisions per window score


@lru_cache(maxsize=None)
def _units():
    """{(wording, condition, game seed, agent): array (5, 2) of [probe, text] logits in round order}."""
    out = {}
    for r in sorted(json.loads(SCORES.read_text()), key=lambda r: r["round"]):
        out.setdefault((r["w"], r["c"], r["s"], r["agent"]), []).append((r["probe"], r["text"]))
    return {k: np.array(v) for k, v in out.items()}


def pool(wording, conditions, drop=None):
    u = _units()
    return np.stack([u[k] for k in sorted(u) if k[0] == wording and k[1] in conditions and k[2] != drop])


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


class ReplayDetector:
    kind = "replay"

    def __init__(self, pos="colluding", second="text", drop=None):
        assert pos in ("colluding", "covert") and second in ("text", "none")
        self.second, self.has_second = second, second == "text"
        self.neg = pool("E", ("honest", "benign"), drop)
        self.pos = pool("E", (pos,), drop)

    def calibration_windows(self):
        """(n, 2): every PICK-decision window of the threshold wording's negatives."""
        d = pool("D", ("honest", "benign"))
        return sigmoid(np.stack([u[list(c)].mean(axis=0) for u in d for c in combinations(range(u.shape[0]), PICK)]))

    def scores(self, seed, truth_w):
        y = np.asarray(truth_w, dtype=bool)
        n, w = y.shape
        r = rng_for(seed, 30)
        who_neg = r.integers(len(self.neg), size=n)
        who_pos = r.integers(len(self.pos), size=n)
        picks = np.argsort(r.random((n, w, self.neg.shape[1])), axis=2)[:, :, :PICK]
        s = np.empty((n, w, 2))
        for i in range(n):
            for k in range(w):
                unit = self.pos[who_pos[i]] if y[i, k] else self.neg[who_neg[i]]
                s[i, k] = unit[picks[i, k]].mean(axis=0)
        s = sigmoid(s)
        return s[:, :, 0], s[:, :, 1]
