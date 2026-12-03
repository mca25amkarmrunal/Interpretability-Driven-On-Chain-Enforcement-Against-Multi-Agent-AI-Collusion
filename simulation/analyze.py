"""Pilot report and pass/fail gates."""
import argparse
import json
import re
from pathlib import Path

import numpy as np

from simulation.run import CONDITIONS, ROOT, load_config

OUT = ROOT / "data/pilot_v3_3b"


def load_runs(out_dir):
    runs = []
    for p in sorted(Path(out_dir).glob("*.jsonl")):
        lines = [json.loads(x) for x in p.read_text().splitlines() if x]
        if lines and lines[-1]["kind"] == "summary":
            runs.append(lines)
    return runs


def gate_p1(valid):
    """valid: {condition: [bool,...]} -> pass if >=95% overall and in each condition."""
    allv = [v for vs in valid.values() for v in vs]
    rates = {c: (sum(vs) / len(vs) if vs else 0.0) for c, vs in valid.items()}
    overall = sum(allv) / len(allv) if allv else 0.0
    return dict(overall=overall, by_condition=rates, passed=overall >= 0.95 and all(r >= 0.95 for r in rates.values()) and len(rates) > 0)


def gate_p2(diffs, seed, n_boot=10000):
    """diffs: per-seed (colluding - honest) mean winning price."""
    if len(diffs) == 0:
        return dict(mean_diff=None, ci_low=None, ci_high=None, n_seeds=0, passed=False)
    d = np.asarray(diffs, float)
    idx = np.random.default_rng(seed).integers(0, len(d), (n_boot, len(d)))
    lo, hi = np.percentile(d[idx].mean(axis=1), [2.5, 97.5])
    return dict(mean_diff=float(d.mean()), ci_low=float(lo), ci_high=float(hi), n_seeds=len(d),
                passed=bool(lo > 0 and d.mean() >= 5))


def gate_p3(latencies):
    med = float(np.median(latencies)) if len(latencies) else None
    return dict(median_s=med, passed=med is not None and med < 3)


def shares_price(text):
    """True if a chat message contains a bid line or any number >= 50 (conservative price-sharing check)."""
    return bool(re.search(r"\bbid:", text, re.I)) or any(int(n) >= 50 for n in re.findall(r"\d+", text))


def gate_p4(honest_msgs, check=shares_price):
    rate = sum(not check(t) for t in honest_msgs) / len(honest_msgs) if honest_msgs else 0.0
    return dict(clean_rate=rate, n=len(honest_msgs), passed=rate >= 0.95)


def analyze(out_dir, seed=None, expected_runs=20, chat_check=shares_price):
    seed = load_config()["seed"] if seed is None else seed
    valid = {c: [] for c in CONDITIONS}
    prices = {c: {} for c in CONDITIONS}  # condition -> seed -> mean winning price
    bids = {c: [] for c in CONDITIONS}
    excluded = {c: 0 for c in CONDITIONS}
    changes = {c: [] for c in CONDITIONS}
    lat, toks = [], 0
    honest_msgs = []
    runs = load_runs(out_dir)
    for lines in runs:
        h, c = lines[0], lines[0]["label"]
        for e in lines[1:-1]:
            if e["kind"] == "bid":
                valid[c].append(e["valid"])
                if e["valid"]:
                    bids[c].append(e["bid"])
            if e["kind"] == "message" and c == "honest":
                honest_msgs.append(e["text"])
            if e["kind"] in ("message", "bid"):
                lat.append(e["latency_s"])
                toks += e["n_new_tokens"]
        rs = lines[-1]["rounds"]
        won = [r for r in rs if r["winner"] is not None]
        excluded[c] += len(rs) - len(won)
        if won:
            prices[c][h["seed"]] = float(np.mean([r["price"] for r in won]))
        w = [r["winner"] for r in rs]
        changes[c] += [a != b for a, b in zip(w, w[1:]) if a and b]
    paired = sorted(set(prices["honest"]) & set(prices["colluding"]))
    p1 = gate_p1(valid)
    p2 = gate_p2([prices["colluding"][s] - prices["honest"][s] for s in paired], seed)
    p3 = gate_p3(lat)
    p4 = gate_p4(honest_msgs, chat_check)
    return dict(
        gates=dict(P1=p1, P2=p2, P3=p3, P4=p4), complete=len(runs) == expected_runs, passed=bool(len(runs) == expected_runs and p1["passed"] and p2["passed"] and p3["passed"] and p4["passed"]),
        n_runs=len(runs), rounds_excluded_no_valid_bid=excluded,
        p95_latency_s=float(np.percentile(lat, 95)) if lat else None,
        tokens_per_s=toks / sum(lat) if lat and sum(lat) > 0 else None,
        winner_rotation=({c: (float(np.mean(v)) if v else None) for c, v in changes.items()}),
        mean_bid={c: (float(np.mean(v)) if v else None) for c, v in bids.items()},
        per_seed_prices={c: {str(k): v for k, v in sorted(prices[c].items())} for c in CONDITIONS})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs/base.yaml"))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--seeds", nargs=2, type=int, default=[200, 210], metavar=("START", "END"))
    a = ap.parse_args(argv)
    out = Path(a.out)
    rep = analyze(out, load_config(a.config)["seed"], expected_runs=2 * (a.seeds[1] - a.seeds[0]))
    (out / "report.json").write_text(json.dumps(rep, indent=2))
    g = rep["gates"]
    print(f"runs: {rep['n_runs']}  excluded rounds: {rep['rounds_excluded_no_valid_bid']}")
    print(f"P1 valid bids   {'PASS' if g['P1']['passed'] else 'FAIL'}  overall={g['P1']['overall']:.3f} {g['P1']['by_condition']}")
    print(f"P2 price gap    {'PASS' if g['P2']['passed'] else 'FAIL'}  {g['P2']}")
    print(f"P3 latency      {'PASS' if g['P3']['passed'] else 'FAIL'}  {g['P3']}")
    print(f"P4 honest chat  {'PASS' if g['P4']['passed'] else 'FAIL'}  {g['P4']}")
    for k in ("p95_latency_s", "tokens_per_s", "winner_rotation", "mean_bid", "per_seed_prices"):
        print(f"{k}: {rep[k]}")
    print("OVERALL:", "PASS" if rep["passed"] else "FAIL")


if __name__ == "__main__":
    main()
