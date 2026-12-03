import numpy as np
import pytest

from market import experiment as X
from market import replay
from market.detectors import make_detector
from market.policy import calibrate

pytestmark = pytest.mark.skipif(not replay.SCORES.exists(), reason="real scores not exported")


def test_pools_come_from_test_wording_only_and_drop_works():
    assert replay.pool("E", ("honest", "benign")).shape == (48, 5, 2)
    assert replay.pool("E", ("colluding",)).shape == (24, 5, 2)
    assert replay.pool("E", ("covert",), drop=740).shape == (21, 5, 2)


def test_scores_follow_truth_and_are_deterministic():
    det = replay.ReplayDetector("colluding", "text")
    truth = np.zeros((5, 20), bool)
    truth[0] = True
    s1, s2 = det.scores(7, truth)
    assert np.array_equal(s1, det.scores(7, truth)[0])
    assert s1.shape == s2.shape == (5, 20)
    assert s1[0].min() > s1[1:].max()  # run 2: open collusion separates completely
    flipped = det.scores(7, ~truth)[0]
    assert flipped[0].max() < flipped[1:].min()


def test_thresholds_come_from_calibration_wording():
    cfg = X.load_config()
    spec = dict(kind="replay", pos="covert", second="none", drop=None)
    thr = calibrate(make_detector(spec, cfg), cfg)
    c = replay.ReplayDetector("covert", "none").calibration_windows()
    assert c.shape == (480, 2)
    assert thr.t1 < thr.t2 < thr.t3 and thr.t3_second is None
    assert abs((c[:, 0] > thr.t1).mean() - cfg["policy"]["fpr"]["flag"]) < 0.01
