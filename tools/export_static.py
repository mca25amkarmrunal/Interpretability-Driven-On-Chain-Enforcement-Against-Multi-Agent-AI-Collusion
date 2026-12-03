"""Save the dashboard's API answers as files, so the site runs without the backend (e.g. on Vercel).

Usage: .venv/bin/python tools/export_static.py   (needs the local data/ folder)
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

OUT = ROOT / "frontend" / "public" / "snapshot"
client = TestClient(app)


def save(name: str, response) -> object:
    response.raise_for_status()
    body = response.json()
    (OUT / name).write_text(json.dumps(body, separators=(",", ":")).replace(str(ROOT), "."))
    return body


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    for name in ("findings", "real", "chain", "pilots"):
        save(f"{name}.json", client.get(f"/api/lab/{name}"))
    for scenario in save("scenarios.json", client.get("/api/lab/scenarios")):
        for seed in scenario["seeds"]:
            save(f"recorded-{scenario['id']}-{seed}.json", client.get(f"/api/lab/recorded/{scenario['id']}/{seed}"))
    pilot = [r for r in client.get("/api/runs").json() if r["dataset"].startswith("pilot")]  # shown on "Early attempts"
    (OUT / "runs.json").write_text(json.dumps(pilot, separators=(",", ":")))
    for r in pilot:
        save(f"runs-{r['dataset']}-{r['run_id']}.json", client.get(f"/api/runs/{r['dataset']}/{r['run_id']}"))
    health = client.get("/api/health").json()
    for check in health["checks"].values():
        check["detail"] = "state when the results were saved"
    (OUT / "health.json").write_text(json.dumps(health))
    # the four preset situations of the Live demo page (frontend/src/pages/Market.jsx, SITUATIONS)
    situations = [("ring_full", "colluding", 2), ("ring_full", "colluding", 0), ("ring_full", "covert", 2), ("competitive", "colluding", 0)]
    for scenario, pos, standby in situations:
        body = {"scenario": scenario, "detector": {"kind": "replay", "auroc": None, "rho": 0.5, "pos": pos, "second": "text"},
                "standby": standby, "outside_price": 150, "appeals": False, "seed": 1, "on_chain": False}
        save(f"sim-{scenario}-{pos}-{standby}.json", client.post("/api/lab/simulate", json=body))


if __name__ == "__main__":
    main()
