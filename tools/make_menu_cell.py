"""Generate colab/menu_7b_cell.py: one cell for a live Colab session that already loaded 7B as gen/info/cfg."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ["simulation/run.py", "simulation/analyze.py", "simulation/menu.py", "simulation/menu_report.py",
         "configs/prompts/honest_menu.yaml", "configs/prompts/colluding_menu.yaml"]
TAIL = """
import importlib, json, os, shutil, sys, time
for _p, _t in FILES.items():
    os.makedirs(os.path.dirname(_p), exist_ok=True)
    open(_p, "w").write(_t)
if os.getcwd() not in sys.path:
    sys.path.insert(0, os.getcwd())
importlib.invalidate_caches()
import simulation.run, simulation.analyze
importlib.reload(simulation.run); importlib.reload(simulation.analyze)
import simulation.menu, simulation.menu_report
importlib.reload(simulation.menu); importlib.reload(simulation.menu_report)

OUT = "data/pilot_menu_7b"
os.makedirs(OUT, exist_ok=True)
t0 = time.time()
for s in range(500, 510):
    for c in ("honest", "colluding"):
        done = simulation.run.run_one(cfg, info, gen, c, s, OUT, game=simulation.menu.play_menu, protocol=4, prompts="menu")
        print(c, s, "written" if done else "skipped", f"{time.time() - t0:.0f}s", flush=True)
rep = simulation.menu_report.report(OUT, seed=cfg["seed"])
json.dump(rep, open(OUT + "/report.json", "w"), indent=2)
for k, v in rep["gates"].items():
    print(k, "PASS" if v["passed"] else "FAIL", v)
print(rep["choice_counts"])
print("OVERALL:", "PASS" if rep["passed"] else "FAIL")
from google.colab import files
files.download(shutil.make_archive("pilot_menu_7b", "zip", OUT))
"""


def build():
    out = ["# Price-menu pilot on the already loaded 7B model, seeds 500..509. Safe to rerun: finished games are skipped.",
           'assert all(n in globals() for n in ("gen", "info", "cfg")), "Model not loaded: run the load cell first."',
           'assert info["model_id"] == "Qwen/Qwen2.5-7B-Instruct", info["model_id"]', "FILES = {}"]
    for f in FILES:
        t = (ROOT / f).read_text()
        assert "\x27\x27\x27" not in t and not t.startswith("\n")
        out.append(f"FILES[{f!r}] = r\x27\x27\x27{t}\x27\x27\x27")
    return "\n".join(out) + TAIL


if __name__ == "__main__":
    (ROOT / "colab/menu_7b_cell.py").write_text(build())
