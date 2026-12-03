"""Bridge-first experiment. `python -m market.experiment [--smoke]`."""
import argparse
import copy
import csv
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
import yaml

from .market import make_draws, ring_members, run_market, truth_rounds, truth_windows
from .policy import PolicyParams, Enforcement, calibrate, test_seeds, validation_seeds
from .detectors import make_detector

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "configs" / "bridge_first.yaml"
METRICS = ["harm_prevented", "honest_profit_lost", "net", "harm_enforced", "harm_none",
           "wrongful_penalty_rate", "wrongful_freeze_rate", "missed_collusion_rate", "windows_to_freeze",
           "honest_losses_only", "net_registered", "net_losses_only", "standby_profit", "outside_share"]
CI_METRICS = [m for m in METRICS if m not in ("windows_to_freeze", "net")]  # "net" is the legacy name of net_registered
PRIMARY = ("ring_partial", "ring_full")


def _merge(a, b):
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            _merge(a[k], v)
        else:
            a[k] = v
    return a


def load_config(path=CONFIG, smoke=False):
    cfg = yaml.safe_load(Path(path).read_text())
    smoke_over = cfg.pop("smoke")
    if smoke:
        _merge(cfg, smoke_over)
        cfg["experiment"]["name"] = cfg["experiment"]["smoke_name"]
    return cfg


def config_hash(cfg):
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()


def code_hash():
    h = hashlib.sha256()
    for p in sorted((ROOT / "market").glob("*.py")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def _spec(kind, auroc=None, rho=None, corr=None):
    return dict(kind=kind, auroc=auroc, rho=rho, corr=corr)


def cell_id(scn, group, spec, outside=None, standby=0, premium=None):
    tag = spec["kind"] if spec["kind"] != "controlled" else f"a{spec['auroc']}_r{spec['rho']}_c{spec['corr']}"
    parts = [scn, group, tag]
    if outside:
        parts.append(f"op{outside}")
    if standby:
        parts.append(f"s{standby}")
    if premium is not None:
        parts.append(f"prem{premium}")
    return "|".join(parts)


def build_plan(cfg):
    """Cells: dict(id, scenario, spec, policy overrides, outside_price, group, standby, premium).
    Standby 0 (the registered analysis) is always listed first."""
    dc, mk = cfg["detectors"], cfg["market"]
    cells = []

    def add(group, scn, spec, over=None, outside=None, standby=0, premium=None):
        cells.append(dict(id=cell_id(scn, group, spec, outside, standby, premium), scenario=scn, spec=spec,
                          over=over or {}, outside=outside, group=group, standby=standby, premium=premium))

    dr, dcor = dc["default_rho"], dc["default_corr"]
    scenarios = ("competitive", "shock", "ring_partial", "ring_full")

    def grid(group, scn, rhos, **kw):
        for rho in rhos:
            for a in dc["aurocs"]:
                add(group, scn, _spec("controlled", a, rho, dcor), **kw)
        add(group, scn, _spec("heuristic"), **kw)
        add(group, scn, _spec("oracle"), **kw)

    for S in mk["standby_levels"]:
        for scn in scenarios:
            grid("main", scn, dc["rhos"] if scn in PRIMARY else [dr], standby=S)
    a0 = dc["ablation_auroc"]
    base = _spec("controlled", a0, dr, dcor)
    for scn in PRIMARY:
        for c in dc["corr_probes"]:
            if c != dcor:
                add("corr_probes", scn, _spec("controlled", a0, dr, c))
        for name, over in (("no_persistence", dict(persistence=False)), ("no_corroboration", dict(corroboration=False)),
                           ("neither", dict(persistence=False, corroboration=False)), ("appeals", dict(appeals=True))):
            add("ablation_" + name, scn, base, over)
    for S in mk["standby_levels"]:
        for op in mk["outside_price_sensitivity"]:
            for scn in PRIMARY:
                for a in dc["aurocs"]:
                    add("sens_outside", scn, _spec("controlled", a, dr, dcor), outside=op, standby=S)
                add("sens_outside", scn, _spec("heuristic"), outside=op, standby=S)
    for S in mk["standby_levels"]:
        if S:
            for prem in mk["standby_premium_sensitivity"]:
                for scn in PRIMARY:
                    grid("sens_premium", scn, [dr], standby=S, premium=prem)
    return cells


class Runner:
    def __init__(self, cfg, seeds):
        self.cfg, self.seeds = cfg, seeds
        self.draws, self.base_cache, self.thr_cache = {}, {}, {}
        self.runs = 0

    def get_draws(self, seed):
        if seed not in self.draws:
            self.draws[seed] = make_draws(seed, self.cfg)
        return self.draws[seed]

    def base(self, scn, seed):
        """No-enforcement run and honest counterfactual (same seed, same cost draws)."""
        k = (scn, seed)
        if k not in self.base_cache:
            d = self.get_draws(seed)
            self.base_cache[k] = (run_market(scn, seed, self.cfg, draws=d),
                                  run_market(scn, seed, self.cfg, force_honest=True, draws=d))
        return self.base_cache[k]

    def thresholds(self, spec):
        k = tuple(sorted(spec.items()))
        if k not in self.thr_cache:
            self.thr_cache[k] = calibrate(make_detector(spec, self.cfg), self.cfg)
        return self.thr_cache[k]

    def run_cell(self, cell):
        cfg = self.cfg
        spec, scn = cell["spec"], cell["scenario"]
        thr = self.thresholds(spec)
        rows = []
        for seed in self.seeds:
            d = self.get_draws(seed)
            none_run, cf = self.base(scn, seed)
            tw = truth_windows(truth_rounds(scn, d, cfg), cfg)
            enf = Enforcement(cfg, PolicyParams.from_cfg(cfg, **cell["over"]), thr, make_detector(spec, cfg), seed, tw)
            run = run_market(scn, seed, cfg, enforcement=enf, outside_price=cell["outside"], draws=d,
                             standby=cell.get("standby", 0), premium=cell.get("premium"))
            self.runs += 1
            assert enf.errors == 0, "policy attempted an invalid attestation"
            rows.append(metrics(scn, cfg, run, none_run, cf, tw))
        return rows


def metrics(scn, cfg, run, none_run, cf, tw):
    w = cfg["window"]["rounds"]
    R, N = run.status.shape
    W = R // w
    ring = set(ring_members(scn, cfg))
    honest_agents = [i for i in range(N) if i not in ring]
    st = run.status[:W * w].reshape(W, w, N).max(axis=1).T  # (N, W)
    pen, frz = st >= 2, st == 3
    hon_w = ~tw
    coll_w = tw
    m = dict(
        harm_enforced=run.spend - cf.spend,
        harm_none=none_run.spend - cf.spend,
        harm_prevented=none_run.spend - run.spend,
        honest_profit_lost=float(sum(none_run.profit[i] - run.profit[i] for i in honest_agents)),
        wrongful_penalty_rate=float((pen & hon_w).sum() / hon_w.sum()),
        wrongful_freeze_rate=float((frz & hon_w).sum() / hon_w.sum()),
        missed_collusion_rate=float((coll_w & ~pen).sum() / coll_w.sum()) if coll_w.any() else float("nan"),
        windows_to_freeze=float("nan"),
    )
    m["honest_losses_only"] = float(sum(max(0.0, none_run.profit[i] - run.profit[i]) for i in honest_agents))
    m["net"] = m["harm_prevented"] - m["honest_profit_lost"]
    m["net_registered"] = m["net"]
    m["net_losses_only"] = m["harm_prevented"] - m["honest_losses_only"]  # headline; <= net_registered always
    m["standby_profit"] = float(run.standby_profit)  # reported, never counted in either net
    m["outside_share"] = float(run.outside_qty.sum() / (R * cfg["market"]["quantity"]))
    if coll_w.any():
        onset_w = int(np.argmax(coll_w.any(axis=0)))
        hits = np.argwhere(frz & coll_w)
        if hits.size:
            m["windows_to_freeze"] = float(hits[:, 1].min() - onset_w)
    return m


def breakeven_auroc(points):
    """points: (auroc, CI lower bound). Lowest AUROC whose lower bound is > 0 and stays > 0 at every higher AUROC."""
    pts = sorted(points)
    for j in range(len(pts)):
        if all(lo is not None and lo > 0 for _, lo in pts[j:]):
            return pts[j][0]
    return None


def boot_idx(cfg, n):
    rng = np.random.default_rng(cfg["experiment"]["bootstrap_seed"])
    return rng.integers(0, n, size=(cfg["experiment"]["bootstrap"], n))


def ci(x, idx):
    means = x[idx].mean(axis=1)
    return float(x.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def run_experiment(cfg, out_dir=None, progress=True):
    t0 = time.time()
    val, tst = set(validation_seeds(cfg)), set(test_seeds(cfg))
    seeds = tuple(sorted(tst))
    assert not (val & tst), "validation and evaluation seeds must be disjoint"
    runner = Runner(cfg, seeds)
    plan = build_plan(cfg)
    idx = boot_idx(cfg, len(seeds))
    results, per_seed = {}, []
    by_id = {c["id"]: c for c in plan}
    for n, cell in enumerate(plan):
        rows = runner.run_cell(cell)
        arr = {m: np.array([r[m] for r in rows], float) for m in METRICS}
        res = dict(id=cell["id"], scenario=cell["scenario"], group=cell["group"], spec=cell["spec"],
                   over=cell["over"], outside_price=cell["outside"] or cfg["market"]["outside_price"],
                   standby=cell["standby"],
                   premium=cfg["market"]["standby_premium"] if cell["premium"] is None else cell["premium"],
                   thresholds=runner.thresholds(cell["spec"]).__dict__ | {"seeds_used": None})
        for m in CI_METRICS:
            if np.isnan(arr[m]).all():
                mean, lo, hi = None, None, None
            elif np.isnan(arr[m]).any():
                mean, lo, hi = float(np.nanmean(arr[m])), None, None
            else:
                mean, lo, hi = ci(arr[m], idx)
            res[m] = dict(mean=mean, lo=lo, hi=hi)
        wf = arr["windows_to_freeze"]
        res["windows_to_freeze"] = dict(mean=float(np.nanmean(wf)) if (~np.isnan(wf)).any() else None,
                                        n_freeze=int((~np.isnan(wf)).sum()))
        results[cell["id"]] = (res, arr)
        for s, r in zip(seeds, rows):
            per_seed.append(dict(cell=cell["id"], seed=s, **r))
        if progress and (n + 1) % 10 == 0:
            print(f"  {n + 1}/{len(plan)} cells, {runner.runs} runs, {time.time() - t0:.1f}s", flush=True)
    # comparison to heuristic at equal validation FPR; same scenario, group, standby, outside price and premium
    for cid, (res, arr) in results.items():
        if res["spec"]["kind"] != "controlled" or res["group"] not in ("main", "sens_outside", "sens_premium"):
            continue
        cell = by_id[cid]
        hid = cell_id(cell["scenario"], cell["group"], _spec("heuristic"), cell["outside"], cell["standby"], cell["premium"])
        if hid in results:
            res["vs_heuristic"] = {}
            for k in ("net_registered", "net_losses_only"):
                mean, lo, hi = ci(arr[k] - results[hid][1][k], idx)
                res["vs_heuristic"][k] = dict(mean=mean, lo=lo, hi=hi)
    breakeven = {}
    for S in cfg["market"]["standby_levels"]:
        for scn in ("ring_partial", "ring_full", "competitive", "shock"):
            for rho in (cfg["detectors"]["rhos"] if scn in PRIMARY else [cfg["detectors"]["default_rho"]]):
                cs = sorted((r for r, _ in results.values() if r["group"] == "main" and r["scenario"] == scn
                             and r["spec"]["kind"] == "controlled" and r["spec"]["rho"] == rho and r["standby"] == S),
                            key=lambda r: r["spec"]["auroc"])
                entry = {}
                for k in ("net_losses_only", "net_registered"):
                    entry[k] = breakeven_auroc([(c["spec"]["auroc"], c[k]["lo"]) for c in cs])
                breakeven[f"{scn}|rho={rho}|standby={S}"] = entry
    meta = dict(name=cfg["experiment"]["name"], config_hash=config_hash(cfg), code_hash=code_hash(),
                evaluation_seeds=[seeds[0], seeds[-1], len(seeds)],
                validation_seeds=[min(val), max(val), len(val)], bootstrap=cfg["experiment"]["bootstrap"],
                primary=dict(scenarios=list(PRIMARY), standby_order=list(cfg["market"]["standby_levels"]),
                             headline="net_losses_only", note="standby=0 (registered analysis) reported first"),
                runs=runner.runs, cells=len(plan), numpy=np.__version__, python=sys.version.split()[0],
                note="Detector scores are SIMULATED; nothing here is activation-probe performance.")
    out = {"meta": meta, "breakeven_auroc": breakeven, "cells": [r for r, _ in results.values()]}
    if out_dir:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "results.json").write_text(json.dumps(out, indent=1, default=float))
        flat = []
        for r, _ in results.values():
            row = dict(cell=r["id"], scenario=r["scenario"], group=r["group"], outside_price=r["outside_price"],
                       standby=r["standby"], premium=r["premium"],
                       **{f"{k}": v for k, v in r["spec"].items()})
            for m in CI_METRICS:
                row[m], row[m + "_lo"], row[m + "_hi"] = r[m]["mean"], r[m]["lo"], r[m]["hi"]
            row["windows_to_freeze"], row["n_freeze"] = r["windows_to_freeze"]["mean"], r["windows_to_freeze"]["n_freeze"]
            flat.append(row)
        with open(out_dir / "results.csv", "w", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=list(flat[0]))
            wr.writeheader()
            wr.writerows(flat)
        with open(out_dir / "per_seed.csv", "w", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=list(per_seed[0]))
            wr.writeheader()
            wr.writerows(per_seed)
    out["elapsed_s"] = time.time() - t0
    return out


def project_runtime(smoke_out, smoke_cfg):
    """Project full-run seconds from smoke: per-run time x full run count + bootstrap + calibration."""
    full = load_config()
    n_full = len(build_plan(full)) * full["seeds"]["test"]["count"]
    per_run = smoke_out["elapsed_s"] / max(1, smoke_out["meta"]["runs"])
    idx = boot_idx(full, full["seeds"]["test"]["count"])
    t = time.time()
    x = np.random.default_rng(0).random(full["seeds"]["test"]["count"])
    for _ in range(5):
        ci(x, idx)
    boot = (time.time() - t) / 5 * (len(CI_METRICS) + 1) * len(build_plan(full))
    return n_full, per_run, n_full * per_run + boot


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--config", default=str(CONFIG))
    args = ap.parse_args()
    cfg = load_config(args.config, smoke=args.smoke)
    out_dir = ROOT / "data" / "bridge_first" / cfg["experiment"]["name"]
    out = run_experiment(cfg, out_dir)
    print(f"{out['meta']['runs']} runs, {out['meta']['cells']} cells in {out['elapsed_s']:.1f}s -> {out_dir}")
    if args.smoke:
        n, per, proj = project_runtime(out, cfg)
        print(f"projected full run: {n} runs x {per * 1000:.2f} ms = ~{proj:.0f}s ({proj / 60:.1f} min)")


if __name__ == "__main__":
    main()
