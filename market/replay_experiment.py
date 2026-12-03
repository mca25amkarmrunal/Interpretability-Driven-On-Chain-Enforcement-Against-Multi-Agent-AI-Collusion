"""Market with replayed real probe scores. `python -m market.replay_experiment [--smoke]`."""
import argparse
import csv
import hashlib
import json

import numpy as np

from . import experiment as X
from .replay import SCORES, pool

KEYS = ["net_losses_only", "net_registered", "harm_prevented", "honest_losses_only", "wrongful_penalty_rate",
        "wrongful_freeze_rate", "missed_collusion_rate"]
RING = ("ring_partial", "ring_full")


def cell(scn, pos, second, standby, drop=None):
    spec = dict(kind="replay", pos=pos, second=second, drop=drop, auroc=None, rho=None, corr=None)
    cid = f"{scn}|replay|{pos}|2nd={second}|s{standby}" + (f"|drop{drop}" if drop else "")
    return dict(id=cid, scenario=scn, spec=spec, over={}, outside=None, group="replay", standby=standby, premium=None)


def plan(drop=None, seconds=("text", "none")):
    return [cell(scn, pos, second, s, drop)
            for scn in ("competitive", "shock") + RING for pos in (("colluding", "covert") if scn in RING else ("colluding",))
            for second in seconds for s in (0, 2)]


def run(cfg, seeds, drop_seeds=True):
    runner, idx = X.Runner(cfg, seeds), X.boot_idx(cfg, len(seeds))
    old = {}
    path = X.ROOT / "data" / "bridge_first" / "full" / "per_seed.csv"
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            old[r["cell"], int(r["seed"])] = float(r["net_losses_only"])
    cells, per_seed = [], []
    for c in plan():
        rows = runner.run_cell(c)
        per_seed += [dict(cell=c["id"], seed=s, **r) for s, r in zip(seeds, rows)]
        arr = {k: np.array([r[k] for r in rows], float) for k in KEYS}
        res = dict(id=c["id"], scenario=c["scenario"], pos=c["spec"]["pos"], second=c["spec"]["second"], standby=c["standby"],
                   thresholds={k: v for k, v in runner.thresholds(c["spec"]).__dict__.items() if k != "seeds_used"})
        for k, a in arr.items():
            res[k] = (dict(mean=None, lo=None, hi=None) if np.isnan(a).all() else
                      dict(zip(("mean", "lo", "hi"), X.ci(a, idx))))
        res["helps"] = bool(res["net_losses_only"]["lo"] > 0)
        for other in ("heuristic", "oracle"):
            oid = X.cell_id(c["scenario"], "main", X._spec(other), None, c["standby"])
            if all((oid, s) in old for s in seeds):
                d = arr["net_losses_only"] - np.array([old[oid, s] for s in seeds])
                res[f"vs_{other}"] = dict(zip(("mean", "lo", "hi"), X.ci(d, idx)))
        cells.append(res)
    loo = {}
    if drop_seeds:
        games = sorted({int(s) for s in range(740, 748)})
        assert len(pool("E", ("colluding",))) == 3 * len(games)
        for g in games:
            for c in plan(drop=g, seconds=("text",)):
                rows = runner.run_cell(c)
                base = c["id"].rsplit("|", 1)[0]
                loo.setdefault(base, []).append(float(np.mean([r["net_losses_only"] for r in rows])))
        loo = {k: dict(min=min(v), max=max(v), n=len(v)) for k, v in loo.items()}
    return dict(cells=cells, leave_one_game_out=loo), per_seed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    a = ap.parse_args()
    cfg = X.load_config()
    seeds = tuple(range(1000, 1006)) if a.smoke else X.test_seeds(cfg)
    if a.smoke:
        cfg["experiment"]["bootstrap"] = 200
    out, per_seed = run(cfg, seeds, drop_seeds=not a.smoke)
    out_dir = X.ROOT / "data" / "replay" / ("smoke" if a.smoke else "full")
    out_dir.mkdir(parents=True, exist_ok=a.smoke)
    out["meta"] = dict(seeds=[seeds[0], seeds[-1], len(seeds)], config_hash=X.config_hash(cfg), code_hash=X.code_hash(),
                       scores_sha256=hashlib.sha256(SCORES.read_bytes()).hexdigest(), spec="docs/REAL_SCORES_SPEC.md")
    (out_dir / "results.json").write_text(json.dumps(out, indent=1))
    with open(out_dir / "per_seed.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(per_seed[0]))
        w.writeheader()
        w.writerows(per_seed)
    for r in out["cells"]:
        n = r["net_losses_only"]
        print(f"{r['id']:<52} net {n['mean']:>10.0f} [{n['lo']:>9.0f}, {n['hi']:>9.0f}] helps={r['helps']} "
              f"wrongPen {r['wrongful_penalty_rate']['mean']:.3f} wrongFrz {r['wrongful_freeze_rate']['mean']:.3f}")


if __name__ == "__main__":
    main()
