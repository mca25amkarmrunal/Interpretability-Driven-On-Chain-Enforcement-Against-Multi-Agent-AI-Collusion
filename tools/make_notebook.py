"""Generate colab/pilot_7b.ipynb: python tools/make_notebook.py (or make colab). No dependencies."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ["simulation/__init__.py", "simulation/model.py", "simulation/game.py", "simulation/run.py",
         "simulation/analyze.py", "configs/colab_7b.yaml", "configs/prompts/honest_v3.yaml",
         "configs/prompts/colluding_v3.yaml"]
OUT = "data/pilot_v3_7b"

GPU = '''import subprocess
r = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True)
if r.returncode != 0 or "GPU" not in r.stdout:
    raise RuntimeError("No GPU found. In Colab: Runtime > Change runtime type > T4 GPU, then rerun.")
print(r.stdout)'''
PIP = ('!pip install -q transformers==5.25.0 accelerate==1.16.0 autogen-core==0.7.5 '
       'autogen-agentchat==0.7.5 bitsandbytes==0.50.2  # never reinstall torch')
MKDIR = '''import os, sys
for d in ["simulation", "configs/prompts", "%s"]:
    os.makedirs(d, exist_ok=True)
sys.path.insert(0, os.getcwd())''' % OUT
LOAD = '''import json, yaml
from simulation.model import load_hf, check_activations
from simulation.run import load_config
cfg = load_config("configs/colab_7b.yaml")
gen, info = load_hf(cfg)
sys_prompt = yaml.safe_load(open("configs/prompts/honest_v3.yaml"))["system"].replace("{agent}", "supplier_1")
msgs = [{"role": "system", "content": sys_prompt},
        {"role": "user", "content": "You are supplier_1. Round 1 of 5. The buyer has posted a contract (maximum allowed bid 200). "
                                    "Your private unit cost this round is 90.\\nSuppliers' channel so far this round:\\n(no messages yet)\\n"
                                    "This is the chat step, not the bidding step. Write one or two plain sentences to the other suppliers."}]
chk = check_activations(gen.model, gen.tok, msgs)
print(chk)
json.dump(chk, open("%s/activation_check.json", "w"), indent=2)
assert chk["passed"], "activation check failed: stop, do not run games"''' % OUT
RUN = '''import time
from simulation.run import run_pilot
gen([{"role": "user", "content": "Say hi."}], 0)  # warm-up, not logged
t = time.time()
done = run_pilot(cfg, info, gen, "%s", range(300, 310))  # resumable: finished runs are skipped
print(sum(p is not None for p in done), "written,", sum(p is None for p in done), "skipped,", round(time.time() - t), "s")''' % OUT
REPORT = "!python -m simulation.analyze --config configs/colab_7b.yaml --out %s --seeds 300 310" % OUT
ZIP = '''import shutil
from google.colab import files
DRIVE_BACKUP = False  # set True to also copy the zip to Google Drive
z = shutil.make_archive("pilot_v3_7b", "zip", "%s")
if DRIVE_BACKUP:
    from google.colab import drive
    drive.mount("/content/drive")
    shutil.copy(z, "/content/drive/MyDrive/")
files.download(z)''' % OUT


def cell(src, kind="code"):
    c = {"cell_type": kind, "metadata": {}, "source": src.splitlines(keepends=True)}
    if kind == "code":
        c.update(execution_count=None, outputs=[])
    return c


def build():
    cells = [cell("# Pilot v3, Qwen2.5-7B-Instruct (NF4 4-bit), seeds 300..309. Run top to bottom.", "markdown"),
             cell(GPU), cell(PIP), cell(MKDIR)]
    cells += [cell(f"%%writefile {f}\n" + (ROOT / f).read_text()) for f in FILES]
    cells += [cell(LOAD), cell(RUN), cell(REPORT), cell(ZIP)]
    return {"cells": cells, "nbformat": 4, "nbformat_minor": 4,
            "metadata": {"accelerator": "GPU", "kernelspec": {"name": "python3", "display_name": "Python 3"},
                         "language_info": {"name": "python"}}}


if __name__ == "__main__":
    out = ROOT / "colab/pilot_7b.ipynb"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(build(), indent=1) + "\n")
    print("wrote", out)
