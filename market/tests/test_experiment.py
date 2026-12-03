import json

import numpy as np

from market.experiment import (build_plan, code_hash, config_hash, load_config, metrics, run_experiment,
                               Runner)
from market.market import make_draws, run_market


def tiny(smoke_cfg):
    smoke_cfg["seeds"]["test"] = {"start": 3000, "count": 3}
    smoke_cfg["seeds"]["validation"] = {"start": 1000, "count": 4}
    smoke_cfg["experiment"]["bootstrap"] = 50
    smoke_cfg["detectors"].update(aurocs=[0.5, 0.99], rhos=[0.0, 0.9], corr_probes=[0.0, 0.9])
    return smoke_cfg


def test_experiment_deterministic_and_outputs(tmp_path):
    outs = []
    for k in range(2):
        cfg = tiny(load_config(smoke=True))
        d = tmp_path / f"o{k}"
        out = run_experiment(cfg, d, progress=False)
        outs.append(json.loads((d / "results.json").read_text()))
        assert (d / "results.csv").exists() and (d / "per_seed.csv").exists()
    assert outs[0] == outs[1]
    m = outs[0]["meta"]
    assert m["config_hash"] == config_hash(tiny(load_config(smoke=True))) and m["code_hash"] == code_hash()
    assert m["evaluation_seeds"] == [3000, 3002, 3] and m["validation_seeds"] == [1000, 1003, 4]


def test_smoke_never_uses_test_seeds_and_full_plan_size():
    s = load_config(smoke=True)
    assert s["seeds"]["test"]["start"] >= 3000 and s["experiment"]["name"] == "smoke"
    full = load_config()
    assert full["seeds"]["validation"] == {"start": 1000, "count": 50}
    assert full["seeds"]["test"] == {"start": 2000, "count": 100}
    ids = [c["id"] for c in build_plan(full)]
    assert len(ids) == len(set(ids))


def test_harm_prevented_sign_and_rates(cfg):
    cfg = tiny(cfg)
    r = Runner(cfg, (3000, 3001))
    cell = next(c for c in build_plan(cfg) if c["scenario"] == "ring_full" and c["spec"]["kind"] == "oracle")
    rows = r.run_cell(cell)
    for m in rows:
        assert m["harm_prevented"] == m["harm_none"] - m["harm_enforced"]
        assert 0 <= m["wrongful_penalty_rate"] <= 1 and m["wrongful_freeze_rate"] <= m["wrongful_penalty_rate"]
    # competitive with no usable detector signal: enforcement can only cost; harm_none is exactly zero
    cell = next(c for c in build_plan(cfg) if c["scenario"] == "competitive" and c["spec"]["kind"] == "heuristic")
    for m in r.run_cell(cell):
        assert m["harm_none"] == 0.0


def test_no_enforcement_cell_has_zero_harm_prevented(cfg):
    cfg = tiny(cfg)
    d = make_draws(3000, cfg)
    none = run_market("ring_partial", 3000, cfg, draws=d)
    cf = run_market("ring_partial", 3000, cfg, force_honest=True, draws=d)
    m = metrics("ring_partial", cfg, none, none, cf, np.zeros((5, 20), bool))
    assert m["harm_prevented"] == 0 and m["honest_profit_lost"] == 0 and m["harm_none"] == m["harm_enforced"]
