"""Export per-decision probe and text scores from data/probe_7b_v2, using the Colab cell's own analysis code."""
import json
import random
import re
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "data" / "probe_7b_v2"
src = (ROOT / "colab" / "probe_7b_v2_cell.py").read_text()


def part(a, b):
    return src[src.index(a):src.index(b)]


ns = dict(np=np, torch=torch, Path=Path, json=json, re=re, random=random)
exec(part("MODEL, REV", "SAVE_TO_DRIVE") + f"OUT = Path({str(D)!r})\n"
     + part("TRAIN_SEEDS, CAL", 'if "model" not in globals():\n    from'), ns)
exec(part("# ---------- prompts", "# ---------- play"), ns)
exec(part("# ---------- analysis", "ua, ub ="), ns)

z = np.load(D / "probe_weights.npz")
probe = (ns["X"] - z["mu"]) / z["sd"] @ z["coef"] + z["intercept"]
assert np.abs(probe - ns["score"]).max() < 0.05, "saved weights do not match the refit probe"
saved = json.loads((D / "scores.json").read_text())
assert max(abs(probe[ns["U"] == u].mean() - v) for u, v in saved.items()) < 1e-6
text = ns["base"]["tfidf_chat_and_reply"]
rows = [dict(w=r["w"], c=r["c"], s=int(r["s"]), agent=r["agent"], round=r["round"],
             probe=float(p), text=float(t)) for r, p, t in zip(ns["R"], probe, text)]
(D / "round_scores.json").write_text(json.dumps(rows))
print(len(rows), "rows; max probe refit difference", float(np.abs(probe - ns["score"]).max()))
