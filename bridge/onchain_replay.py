"""On-chain runs with replayed real probe scores (docs/REAL_SCORES_SPEC.md). `python -m bridge.onchain_replay [--smoke]`."""
import argparse
import json
import sys
import time
from datetime import datetime, timezone

from bridge import onchain_run as O
from market import experiment as X
from market.replay_experiment import cell

CELLS = [("ring_partial", "colluding", 0), ("ring_full", "colluding", 0), ("ring_full", "covert", 0),
         ("ring_full", "colluding", 2), ("shock", "colluding", 0)]
NOTE = ("Scores are real activation-probe scores (run 2) replayed into a simulated market; "
        "local chain; not live detection.")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    a = ap.parse_args(argv)
    cfg = X.load_config()
    cells = [cell(scn, pos, "text", s) for scn, pos, s in CELLS]
    ids = [c["id"] for c in cells]
    if a.smoke:
        seeds, min_faults, csv_rows = tuple(range(1000, 1003)), 1, {}
        name = "replay-smoke-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    else:
        seeds, min_faults, name = tuple(range(2000, 2012)), 10, "replay-full"
        csv_rows = O.load_csv_rows(O.ROOT / "data" / "replay" / "full" / "per_seed.csv")
        missing = [(c, s) for c in ids for s in seeds if (c, s) not in csv_rows]
        if missing:
            raise SystemExit(f"{len(missing)} off-chain rows missing, run market.replay_experiment first: {missing[:3]}")
    O.DETECTOR_VERSION, O.MODEL_ID = "probe-v2", "Qwen/Qwen2.5-7B-Instruct@a09a3545"
    out_dir = O.ROOT / "data" / "onchain" / name
    out_dir.mkdir(parents=True, exist_ok=False)
    t0 = time.time()
    with O.hardhat_node() as url:
        records, _ = O.run_all(url, cfg, cells, seeds, out_dir, csv_rows, min_faults, progress=False)
    n = len(cells) * len(seeds)
    marks, rep = O.evaluate(records, n, min_faults), O.reports(records)
    out = O.write_outputs(out_dir, name, cfg, ids, seeds, records, marks, rep, time.time() - t0, a.smoke,
                          note=NOTE, spec="docs/REAL_SCORES_SPEC.md")
    for k, m in marks.items():
        print(f"{k}: {'PASS' if m['pass'] else 'FAIL'}  {json.dumps(m['observed'], default=O._jsonable)[:260]}")
    for c in ids:
        r = [x for x in records if x["cell"] == c]
        print(c, "attestations", sum(x.get("n_attestations", 0) for x in r))
    print(f"{n} runs in {out['meta']['elapsed_s']:.0f}s -> {out_dir}")
    return 0 if out["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
