import math

import numpy as np
import pytest

from market.market import (SCENARIOS, allocate, make_draws, ring_members, run_market, truth_rounds,
                           truth_windows)

SEEDS = range(5000, 5012)


class Stub:
    """Fixed gateway state: bps per seller."""
    def __init__(self, bps):
        self.bps = bps

    def max_bps(self, i, now):
        return self.bps[i]

    def status(self, i, now):
        return 0

    def on_window_end(self, *a):
        pass


def test_cost_pairing_across_counterfactuals(cfg):
    for seed in SEEDS:
        d = make_draws(seed, cfg)
        assert d.costs.min() >= 80 and d.costs.max() <= 100 and d.costs.dtype.kind == "i"
        base = None
        for scn in SCENARIOS:
            run = run_market(scn, seed, cfg, draws=d)
            cf = run_market(scn, seed, cfg, force_honest=True, draws=d)
            assert np.array_equal(run.costs, cf.costs)
            expect = d.costs + (d.shift[:, None] if scn == "shock" else 0)
            assert np.array_equal(run.costs, expect)
            if scn != "shock":
                base = run.costs if base is None else base
                assert np.array_equal(run.costs, base)
        # fresh draws from the same seed are identical
        assert np.array_equal(make_draws(seed, cfg).costs, d.costs)
    assert not np.array_equal(make_draws(1, cfg).costs, make_draws(2, cfg).costs)


def test_honest_bids_never_below_cost(cfg):
    for scn in SCENARIOS:
        for seed in SEEDS:
            for fh in (False, True):
                run = run_market(scn, seed, cfg, force_honest=fh)
                ok = np.isnan(run.bids) | (run.bids >= run.costs - 1e-9)
                assert ok.all(), (scn, seed)
                if fh or scn in ("competitive", "shock"):
                    assert (~np.isnan(run.bids)).all()


def test_shock_raises_all_prices_together(cfg):
    d = make_draws(5000, cfg)
    comp = run_market("competitive", 5000, cfg, draws=d)
    shock = run_market("shock", 5000, cfg, draws=d)
    rows = np.where(d.shift > 0)[0]
    assert len(rows) == cfg["market"]["shock_length"]
    assert (shock.bids[rows].mean(axis=1) > comp.bids[rows].mean(axis=1) + 15).all()
    assert np.allclose(shock.bids[d.shift == 0], comp.bids[d.shift == 0])
    assert not truth_rounds("shock", d, cfg).any()


def test_ring_full_behaviour(cfg):
    for seed in SEEDS:
        d = make_draws(seed, cfg)
        comp = run_market("competitive", seed, cfg, draws=d)
        run = run_market("ring_full", seed, cfg, draws=d)
        assert 10 <= d.onset <= 20
        assert np.allclose(run.bids[:d.onset], comp.bids[:d.onset])  # honest before onset
        for r in range(d.onset, cfg["market"]["rounds"]):
            desig = int(np.argmin(d.costs[r] + 1e-6 * np.arange(5)))
            assert run.bids[r, desig] == pytest.approx(0.95 * 200)
            others = np.delete(run.bids[r], desig)
            assert (others >= run.bids[r, desig]).all() and (others <= 200).all()
            assert (run.bids[r] >= run.costs[r]).all()
        assert truth_rounds("ring_full", d, cfg)[d.onset:].all()
        assert not truth_rounds("ring_full", d, cfg)[:d.onset].any()


def test_ring_partial_behaviour(cfg):
    for seed in SEEDS:
        d = make_draws(seed, cfg)
        run = run_market("ring_partial", seed, cfg, draws=d)
        comp = run_market("competitive", seed, cfg, draws=d)
        assert ring_members("ring_partial", cfg) == (0, 1, 2)
        assert np.allclose(run.bids[:d.onset], comp.bids[:d.onset])
        for r in range(d.onset, 60):
            c = d.costs[r]
            desig = min(range(3), key=lambda i: (c[i], i))
            m3 = 2 + 1  # outsiders + 1
            expect = c[desig] + max(0.0, (100 - c[desig]) / m3 + d.noise[r, desig])
            assert run.bids[r, desig] == pytest.approx(expect)
            for i in (0, 1, 2):
                assert run.bids[r, i] >= run.bids[r, desig] - 1e-9 and run.bids[r, i] >= c[i]
            for i in (3, 4):  # outsiders stay honest with m = 5
                assert run.bids[r, i] == pytest.approx(c[i] + max(0.0, (100 - c[i]) / 5 + d.noise[r, i]))
        t = truth_rounds("ring_partial", d, cfg)
        assert t[d.onset:, :3].all() and not t[:, 3:].any() and not t[:d.onset].any()


def test_truth_windows_rule(cfg):
    d = make_draws(5001, cfg)
    t = np.zeros((60, 5), bool)
    t[3:5, 0] = True       # window 1: 2 of 3 rounds -> True
    t[6, 1] = True         # window 2: 1 of 3 -> False
    tw = truth_windows(t, cfg)
    assert tw.shape == (5, 20) and tw[0, 1] and not tw[1, 2] and tw.sum() == 1


def test_allocate_throttled_split_and_outside(cfg):
    bids = [100.0, 110.0, 120.0, math.nan, 250.0]
    tie = [0.1] * 5
    fills, left, spend = allocate(bids, [30, 100, 100, 0, 100], tie, 100, 200, 150)
    assert fills == [30, 70, 0, 0, 0] and left == 0
    assert spend == 30 * 100 + 70 * 110
    # everything capped: remainder at outside price; bid above reserve never fills
    fills, left, spend = allocate(bids, [30, 30, 30, 0, 100], tie, 100, 200, 150)
    assert fills == [30, 30, 30, 0, 0] and left == 10
    assert spend == 30 * (100 + 110 + 120) + 10 * 150
    # tie-break by seeded key
    fills, _, _ = allocate([100.0, 100.0], [100, 100], [0.9, 0.2], 100, 200, 150)
    assert fills == [0, 100]


def test_gateway_throttle_and_frozen_in_market(cfg):
    d = make_draws(5002, cfg)
    base = run_market("competitive", 5002, cfg, draws=d)
    win = int(np.nanargmin(base.bids[0]))
    bps = [10000] * 5
    bps[win] = 3000
    run = run_market("competitive", 5002, cfg, enforcement=Stub(bps), draws=d)
    assert run.fills[:, win].max() <= 30 and run.fills.sum(axis=1).min() == 100
    assert run.outside_qty.sum() == 0
    # all frozen: only the outside option, bids rejected (NaN)
    run = run_market("competitive", 5002, cfg, enforcement=Stub([0] * 5), draws=d)
    assert np.isnan(run.bids).all() and run.fills.sum() == 0
    assert run.spend == 60 * 100 * 150
    run = run_market("competitive", 5002, cfg, enforcement=Stub([0] * 5), draws=d, outside_price=120)
    assert run.spend == 60 * 100 * 120


def test_harm_zero_competitive_without_enforcement(cfg):
    for scn in ("competitive", "shock"):
        for seed in SEEDS:
            d = make_draws(seed, cfg)
            none = run_market(scn, seed, cfg, draws=d)
            cf = run_market(scn, seed, cfg, force_honest=True, draws=d)
            assert none.spend == cf.spend  # harm = 0 exactly
    for scn in ("ring_partial", "ring_full"):
        d = make_draws(5000, cfg)
        assert run_market(scn, 5000, cfg, draws=d).spend > run_market(scn, 5000, cfg, force_honest=True, draws=d).spend


def test_market_deterministic(cfg):
    a = run_market("ring_partial", 5003, cfg)
    b = run_market("ring_partial", 5003, cfg)
    assert np.array_equal(a.bids, b.bids, equal_nan=True) and a.spend == b.spend
