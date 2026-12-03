import asyncio
import json
import os
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect

router = APIRouter(prefix="/api")
NAME = re.compile(r"^[A-Za-z0-9_-]+$")
STEP_SECONDS = 0.5  # delay between replayed events at speed 1


def data_root() -> Path:
    return Path(os.environ.get("COLLUSION_DATA", Path(__file__).resolve().parents[2] / "data"))


def load(path: Path) -> dict | None:
    """Parse a finished run; None if unfinished, corrupt or not a run."""
    try:
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        header, summary = rows[0], rows[-1]
        if header["kind"] != "header" or summary["kind"] != "summary":
            return None
        events = [{k: v for k, v in r.items() if k != "prompt"} for r in rows[1:-1]]
        return {"header": header, "events": events, "summary": summary}
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None


def scan() -> dict[tuple[str, str], dict]:
    runs = {}
    root = data_root()
    for d in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        for f in sorted(d.glob("*.jsonl")):
            run = load(f)
            if run and NAME.match(d.name) and NAME.match(f.stem):
                runs[(d.name, f.stem)] = run
    return runs


def find(dataset: str, run_id: str) -> dict | None:
    if not (NAME.match(dataset) and NAME.match(run_id)):
        return None
    return scan().get((dataset, run_id))


@router.get("/runs")
def list_runs() -> list[dict]:
    out = []
    for (dataset, run_id), r in scan().items():
        h, s = r["header"], r["summary"]
        prices = [x["price"] for x in s.get("rounds", []) if x.get("price") is not None]
        out.append(
            {
                "dataset": dataset,
                "run_id": run_id,
                "label": h.get("label"),
                "style": h.get("style"),
                "seed": h.get("seed"),
                "model_id": h.get("model_id"),
                "protocol_version": h.get("protocol_version"),
                "n_messages": sum(e["kind"] == "message" for e in r["events"]),
                "n_invalid_bids": s.get("n_invalid_bids"),
                "mean_price": sum(prices) / len(prices) if prices else None,
            }
        )
    return out


@router.get("/runs/{dataset}/{run_id}")
def get_run(dataset: str, run_id: str) -> dict:
    run = find(dataset, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    return run


@router.websocket("/ws/replay/{dataset}/{run_id}")
async def replay(websocket: WebSocket, dataset: str, run_id: str, speed: float = Query(1.0, ge=0.5, le=20)) -> None:
    run = find(dataset, run_id)
    if run is None:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        for e in run["events"]:
            await websocket.send_json(e)
            await asyncio.sleep(STEP_SECONDS / speed)
        await websocket.send_json({"type": "end"})
    except (WebSocketDisconnect, RuntimeError):
        pass
