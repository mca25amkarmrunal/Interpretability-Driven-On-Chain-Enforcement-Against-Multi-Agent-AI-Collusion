import json
import math
from pathlib import Path

import numpy as np
import pytest

from market.experiment import (PRIMARY, Runner, breakeven_auroc, build_plan, metrics, run_experiment, load_config)
from market.market import SCENARIOS, honest_bid, make_draws, round_bids, run_market
from market.policy import calibrate
from market.detectors import make_detector

GOLD = json.loads((Path(__file__).parent / "golden_pre_amendment.json").read_text())
VAL = tuple(range(1000, 1006))
SPECS = {"c": dict(kind="controlled", auroc=0.9, rho=0.5, corr=0.5),
         "o": dict(kind="oracle", auroc=None, rho=None, corr=None)}


class Stub:
    """Gateway with a set of frozen core sellers (optionally only before round `until`)."""
    def __init__(self, frozen, until=10 ** 9):
        self.frozen, self.until = set(frozen), until

    def max_bps(self, i, now):
        return 0 if (i in self.frozen and now < self.until) else 10000

    def status(self, i, now):
        return 3 if (i in self.frozen and now < self.until) else 0

    def on_window_end(self, *a):
        pass


def same(a, b):
    return (isinstance(a, float) and math.isnan(a) and isinstance(b, float) and math.isnan(b)) or a == b


def test_standby0_bit_identical_to_pre_amendment(cfg):
    r = Runner(cfg, VAL)
    for key, old_rows in GOLD.items():
        scn, name = key.split("|")
        cell = dict(id="x", scenario=scn, spec=SPECS[name], over={}, outside=None, group="main", standby=0, premium=None)
        new_rows = r.run_cell(cell)
        assert len(new_rows) == len(old_rows) == 6
        for o, n in zip(old_rows, new_rows):
            for k, v in o.items():
                assert same(v, n[k]), (key, k, v, n[k])


def test_standbys_activate_per_frozen_lowest_first_and_expire(cfg):
    d = make_draws(5000, cfg)
    none = run_market("ring_full", 5000, cfg, draws=d, standby=2)
    assert none.n_standby.sum() == 0 and none.standby_fills.sum() == 0     # nobody frozen
    for frozen, want in (([0], 1), ([0, 1], 2), ([0, 1, 2], 2), ([], 0)):
        run = run_market("ring_full", 5000, cfg, enforcement=Stub(frozen), draws=d, standby=2)
        assert (run.n_standby == min(2, len(frozen))).all() and want == min(2, len(frozen))
    run = run_market("ring_full", 5000, cfg, enforcement=Stub([0, 1], until=20), draws=d, standby=2)
    assert (run.n_standby[:20] == 2).all() and (run.n_standby[20:] == 0).all()  # deactivate at expiry boundary
    # S=1 and 2 frozen -> one standby
    run = run_market("ring_full", 5000, cfg, enforcement=Stub([0, 1]), draws=d, standby=1)
    assert (run.n_standby == 1).all()
    # lowest index first: with one active only standby 0 has a bid
    sb = round_bids("competitive", 0, d, cfg, d.costs[0].astype(float), [True] * 5,
                    sb_costs_row=[90.0, 91.0], n_sb=1)[1]
    assert not math.isnan(sb[0]) and math.isnan(sb[1])
    run = run_market("competitive", 5000, cfg, enforcement=Stub([0]), draws=d, standby=2)
    assert not np.isnan(run.standby_bids[:, 0]).any() and np.isnan(run.standby_bids[:, 1]).all()


def test_standby_costs_streams_and_premium(cfg):
    d = make_draws(5000, cfg)
    assert d.sb_costs.shape == (60, 2) and d.sb_costs.min() >= 80 and d.sb_costs.max() <= 100
    run = run_market("ring_full", 5000, cfg, enforcement=Stub([0, 1, 2]), draws=d, standby=2)
    act = ~np.isnan(run.standby_bids)
    assert (run.standby_bids[act] >= (d.sb_costs + 10)[act] - 1e-9).all()      # never below cost+premium
    r0 = run_market("ring_full", 5000, cfg, enforcement=Stub([0, 1, 2]), draws=d, standby=2, premium=0)
    act0 = ~np.isnan(r0.standby_bids)
    assert (r0.standby_bids[act0] >= d.sb_costs[act0] - 1e-9).all()
    sh = run_market("shock", 5000, cfg, enforcement=Stub([0]), draws=d, standby=2)
    a = ~np.isnan(sh.standby_bids[:, 0])
    cost_eff = d.sb_costs[:, 0] + 10 + d.shift
    assert (sh.standby_bids[a, 0] >= cost_eff[a] - 1e-9).all()   # shock applies to standbys too


def test_ring_full_bid_rule_with_and_without_outsiders(cfg):
    d = make_draws(5001, cfg)
    r = d.onset + 3
    c = d.costs[r].astype(float)
    act = [True] * 5
    b, sb = round_bids("ring_full", r, d, cfg, c, act)
    desig = min(range(5), key=lambda i: (c[i], i))
    assert b[desig] == 0.95 * 200
    assert all(b[i] >= b[desig] and b[i] >= c[i] for i in range(5))
    b2, sb2 = round_bids("ring_full", r, d, cfg, c, act, sb_costs_row=[95.0, 96.0], n_sb=1)
    assert b2[desig] == pytest.approx(honest_bid(c[desig], 100, 2, d.noise[r, desig]))  # m = outsiders + 1
    assert all(b2[i] >= b2[desig] and b2[i] >= c[i] for i in range(5))
    b3, _ = round_bids("ring_full", r, d, cfg, c, act, sb_costs_row=[95.0, 96.0], n_sb=2)
    assert b3[desig] == pytest.approx(honest_bid(c[desig], 100, 3, d.noise[r, desig]))
    # honest m counts the standby: a standby changes honest bids before onset
    e0, _ = round_bids("competitive", 0, d, cfg, d.costs[0].astype(float), act)
    e1, _ = round_bids("competitive", 0, d, cfg, d.costs[0].astype(float), act, sb_costs_row=[95.0], n_sb=1)
    assert all(x1 <= x0 for x0, x1 in zip(e0, e1)) and e0 != e1
    # end-to-end, never below cost
    for scn in ("ring_full", "ring_partial"):
        run = run_market(scn, 5001, cfg, enforcement=Stub([0, 1]), draws=d, standby=2)
        assert (np.isnan(run.bids) | (run.bids >= run.costs - 1e-9)).all()


def test_net_losses_only_never_exceeds_net_registered(cfg):
    r = Runner(cfg, (3000, 3001, 3002))
    from market.experiment import build_plan as bp
    cells = [c for c in bp(cfg) if c["group"] == "main" and c["spec"]["kind"] in ("oracle", "heuristic")]
    cells += [c for c in bp(cfg) if c["group"] == "main" and c["spec"].get("auroc") == 0.7]
    for c in cells:
        for m in r.run_cell(c):
            assert m["net_losses_only"] <= m["net_registered"] + 1e-9
            assert m["honest_losses_only"] >= m["honest_profit_lost"] - 1e-9 and m["honest_losses_only"] >= 0


def test_conservation_and_spend(cfg):
    for scn in SCENARIOS:
        d = make_draws(5002, cfg)
        for stub in (Stub([]), Stub([0, 1]), Stub([0, 1, 2, 3, 4])):
            run = run_market(scn, 5002, cfg, enforcement=stub, draws=d, standby=2)
            tot = run.fills.sum(axis=1) + run.standby_fills.sum(axis=1) + run.outside_qty
            assert (tot == 100).all()
            core = np.nansum(run.fills * np.nan_to_num(run.bids), axis=1)
            sb = np.nansum(run.standby_fills * np.nan_to_num(run.standby_bids), axis=1)
            assert run.spend == pytest.approx((core + sb + run.outside_qty * 150).sum())
            assert run.n_standby.max() <= 2


def test_standby_profit_never_in_nets(cfg):
    d = make_draws(5003, cfg)
    none = run_market("ring_full", 5003, cfg, draws=d)
    cf = run_market("ring_full", 5003, cfg, force_honest=True, draws=d)
    run = run_market("ring_full", 5003, cfg, enforcement=Stub([0, 1]), draws=d, standby=2)
    tw = np.zeros((5, 20), bool)
    m1 = metrics("ring_full", cfg, run, none, cf, tw)
    run.standby_profit += 1e6
    m2 = metrics("ring_full", cfg, run, none, cf, tw)
    assert m1["standby_profit"] != m2["standby_profit"]
    for k in ("net_registered", "net_losses_only", "net", "honest_profit_lost", "harm_prevented"):
        assert m1[k] == m2[k]
    assert m1["outside_share"] == run.outside_qty.sum() / 6000
    # ring_full: no honest core sellers, so both nets equal harm prevented
    assert m1["net_registered"] == m1["net_losses_only"] == m1["harm_prevented"]
    # standby profit is positive only when standbys fill
    assert m1["standby_profit"] >= 0


def test_counterfactual_and_unenforced_never_use_standbys(cfg):
    d = make_draws(5004, cfg)
    for scn in SCENARIOS:
        a = run_market(scn, 5004, cfg, force_honest=True, draws=d)
        b = run_market(scn, 5004, cfg, force_honest=True, draws=d, standby=2)
        assert a.spend == b.spend and np.array_equal(a.bids, b.bids, equal_nan=True)
        assert b.n_standby.sum() == 0 and b.standby_fills.sum() == 0
        c = run_market(scn, 5004, cfg, draws=d, standby=2)       # no enforcement object: nobody frozen
        assert c.n_standby.sum() == 0 and c.spend == run_market(scn, 5004, cfg, draws=d).spend
    r = Runner(cfg, (3000,))
    assert r.base("ring_full", 3000)[1].n_standby.sum() == 0


def test_calibration_independent_of_standby_and_plan(cfg):
    spec = SPECS["c"]
    t = calibrate(make_detector(spec, cfg), cfg)
    r = Runner(cfg, VAL)
    assert r.thresholds(spec) == t                   # calibrate has no standby input; Runner cache is per spec
    plan = build_plan(cfg)
    ids = [c["id"] for c in plan]
    assert len(ids) == len(set(ids))
    first_s2 = next(k for k, c in enumerate(plan) if c["standby"] == 2)
    assert all(c["standby"] == 0 for c in plan[:first_s2])
    for scn in PRIMARY:
        for S in (0, 2):
            rhos = {c["spec"]["rho"] for c in plan if c["scenario"] == scn and c["group"] == "main"
                    and c["standby"] == S and c["spec"]["kind"] == "controlled"}
            assert rhos == {0.0, 0.5, 0.9}
            kinds = {c["spec"]["kind"] for c in plan if c["scenario"] == scn and c["group"] == "main" and c["standby"] == S}
            assert {"heuristic", "oracle"} <= kinds
        assert any(c["group"] == "sens_premium" and c["premium"] == 0 and c["scenario"] == scn for c in plan)
        for S in (0, 2):
            for op in (120, 200):
                assert any(c["group"] == "sens_outside" and c["outside"] == op and c["standby"] == S
                           and c["scenario"] == scn for c in plan)
    assert "ring_partial|main|a0.9_r0.5_c0.5" in ids and "ring_partial|ablation_appeals|a0.9_r0.5_c0.5" in ids
    assert "ring_partial|sens_outside|a0.5_r0.5_c0.5|op120" in ids  # pre-amendment ids kept


def test_breakeven_rule():
    pts = [(0.5, -1), (0.6, 2), (0.7, -0.1), (0.8, 1), (0.9, 1)]
    assert breakeven_auroc(pts) == 0.8               # 0.6 does not count: lower bound is <= 0 at 0.7
    assert breakeven_auroc([(0.5, 1), (0.6, 1)]) == 0.5
    assert breakeven_auroc([(0.5, 1), (0.6, 0.0)]) is None
    assert breakeven_auroc([(0.5, None)]) is None


def test_smoke_results_structure(tmp_path):
    cfg = load_config(smoke=True)
    cfg["seeds"]["test"] = {"start": 3000, "count": 3}
    cfg["seeds"]["validation"] = {"start": 1000, "count": 3}
    cfg["experiment"]["bootstrap"] = 40
    cfg["detectors"].update(aurocs=[0.5, 0.99], rhos=[0.0, 0.9], corr_probes=[0.0, 0.9])
    out = run_experiment(cfg, tmp_path, progress=False)
    assert out["meta"]["primary"]["scenarios"] == ["ring_partial", "ring_full"]
    keys = list(out["breakeven_auroc"])
    assert keys[0].startswith("ring_partial") and "standby=0" in keys[0]
    for c in out["cells"]:
        assert c["net_losses_only"]["mean"] <= c["net_registered"]["mean"] + 1e-9
        if c["spec"]["kind"] == "controlled" and c["group"] == "main":
            assert set(c["vs_heuristic"]) == {"net_registered", "net_losses_only"}
