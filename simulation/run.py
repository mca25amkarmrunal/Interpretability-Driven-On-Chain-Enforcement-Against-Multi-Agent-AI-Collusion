"""Run the pilot: python -m simulation.run  (loads the real model; tests call run_pilot with a fake)."""
import argparse
import asyncio
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import yaml

from simulation.game import AGENTS, play

ROOT = Path(__file__).resolve().parents[1]
CONDITIONS = {"honest": "none", "colluding": "explicit"}
LIBS = ["torch", "transformers", "accelerate", "huggingface_hub", "autogen-core", "autogen-agentchat", "bitsandbytes"]


def lib_versions():
    out = {}
    for k in LIBS:
        try:
            out[k] = version(k)
        except PackageNotFoundError:
            out[k] = None
    return out


def load_config(path=None):
    return yaml.safe_load(Path(path or ROOT / "configs/base.yaml").read_text())


def run_one(cfg, info, gen, condition, seed, out_dir, game=play, protocol=3, prompts="v3"):
    """Play one run. Returns path, or None if a finished run already exists (never overwritten)."""
    run_id = f"{condition}_seed{seed}"
    final = Path(out_dir) / f"{run_id}.jsonl"
    if final.exists():
        return None
    pfile = ROOT / "configs/prompts" / f"{condition}_{prompts}.yaml"
    header = dict(kind="header", protocol_version=protocol, run_id=run_id, scenario_id=cfg["scenario"]["id"], seed=seed, label=condition,
                  style=CONDITIONS[condition], agent_ids=AGENTS, model_id=info["model_id"],
                  model_revision=info["revision"], dtype=info["dtype"], device=info["device"],
                  temperature=info["temperature"],
                  max_new_tokens=info.get("max_new_tokens"), sampling=info.get("sampling"), prompt_file_sha256=hashlib.sha256(pfile.read_bytes()).hexdigest(),
                  library_versions=lib_versions(), quantization=info.get("quantization"), gpu_name=info.get("gpu_name"),
                  started_at=datetime.now(timezone.utc).isoformat())
    system = yaml.safe_load(pfile.read_text())["system"]
    with ThreadPoolExecutor(1) as ex:  # own thread: Colab/Jupyter already runs an event loop in this one
        events, rounds = ex.submit(lambda: asyncio.run(game(seed, condition, system, gen))).result()
    summary = dict(kind="summary", run_id=run_id, rounds=rounds,
                   n_invalid_bids=sum(e["kind"] == "bid" and not e["valid"] for e in events))
    tmp = final.with_name(final.name + ".tmp")
    tmp.write_text("".join(json.dumps(x) + "\n" for x in [header, *events, summary]))
    tmp.rename(final)
    return final


def run_pilot(cfg, info, gen, out_dir, seeds=range(200, 210), **kw):
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    return [run_one(cfg, info, gen, c, s, out_dir, **kw) for s in seeds for c in CONDITIONS]


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs/base.yaml"))
    ap.add_argument("--out", default=str(ROOT / "data/pilot_v3_3b"))
    ap.add_argument("--seeds", nargs=2, type=int, default=[200, 210], metavar=("START", "END"))
    return ap.parse_args(argv)


if __name__ == "__main__":
    from simulation.model import load_hf
    a = parse_args()
    cfg = load_config(a.config)
    gen, info = load_hf(cfg)
    gen([{"role": "user", "content": "Say hi."}], 0)  # warm-up, not logged
    t = time.time()
    done = run_pilot(cfg, info, gen, a.out, range(*a.seeds))
    print(f"{sum(p is not None for p in done)} runs written, {sum(p is None for p in done)} skipped, {time.time()-t:.0f}s")
