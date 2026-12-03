import asyncio
import importlib.metadata
import os
import shutil
import time
from pathlib import Path

import httpx
import yaml
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.lab import router as lab_router
from app.runs import router as runs_router

VERSION = "0.1.0"
PHASE = 0
CONFIG_PATH = Path(os.environ.get("COLLUSION_CONFIG", Path(__file__).resolve().parents[2] / "configs" / "base.yaml"))
CHAIN_URL = "http://127.0.0.1:8545"
HEARTBEAT_SECONDS = 2

app = FastAPI(title="collusion-enforcement", version=VERSION)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5174", "http://127.0.0.1:5174"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(runs_router)
app.include_router(lab_router)


def check_config() -> dict:
    try:
        cfg = yaml.safe_load(CONFIG_PATH.read_text())
        if not isinstance(cfg, dict):
            raise ValueError("config is not a mapping")
        return {"ok": True, "detail": f"{CONFIG_PATH.name}: scenario {cfg['scenario']['id']}, seed {cfg['seed']}"}
    except Exception as e:
        return {"ok": False, "detail": f"{type(e).__name__}: {e}"}


def check_autogen() -> dict:
    try:
        v = importlib.metadata.version("autogen-agentchat")
        import autogen_agentchat  # noqa: F401

        return {"ok": True, "detail": f"autogen-agentchat {v}"}
    except Exception as e:
        return {"ok": False, "detail": f"{type(e).__name__}: {e}"}


def check_torch() -> dict:
    try:
        import torch

        mps = bool(torch.backends.mps.is_available())
        return {"ok": mps, "detail": f"torch {torch.__version__}, MPS {'available' if mps else 'not available'}"}
    except Exception as e:
        return {"ok": False, "detail": f"{type(e).__name__}: {e}"}


def check_chain() -> dict:
    try:
        r = httpx.post(
            CHAIN_URL,
            json={"jsonrpc": "2.0", "method": "eth_chainId", "params": [], "id": 1},
            timeout=0.5,
        )
        chain_id = int(r.json()["result"], 16)
        return {"ok": True, "detail": f"chain id {chain_id} at {CHAIN_URL}"}
    except Exception as e:
        return {"ok": False, "detail": f"not reachable at {CHAIN_URL} ({type(e).__name__})"}


def check_ollama() -> dict:
    path = shutil.which("ollama")
    return {"ok": path is not None, "detail": path or "ollama binary not found on PATH"}


@app.get("/api/health")
def health() -> dict:
    config = check_config()
    checks = {
        "config": config,
        "autogen": check_autogen(),
        "torch_mps": check_torch(),
        "chain": check_chain(),
        "ollama": check_ollama(),
    }
    return {
        "status": "ok" if config["ok"] else "error",
        "version": VERSION,
        "phase": PHASE,
        "checks": checks,
    }


@app.websocket("/api/ws")
async def ws(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        await websocket.send_json({"type": "hello", "version": VERSION})
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            await websocket.send_json({"type": "heartbeat", "ts": time.time()})
    except (WebSocketDisconnect, RuntimeError):
        pass
