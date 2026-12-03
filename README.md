# Collusion Enforcement

Detects collusion among LLM agents from model activations and enforces it via smart contracts. See `docs/Research_Blueprint.pdf` and `docs/PHASE0_SPEC.md`.

Phase 0 is the foundation only: FastAPI health/WebSocket backend, React dashboard shell, and a Hardhat smoke project. The scenario (procurement bidding) and model (Qwen2.5-3B-Instruct) in `configs/base.yaml` are provisional.

## Run
    make setup      # venv, pip, npm installs
    make chain      # local chain on 127.0.0.1:8545 (optional)
    make backend    # http://127.0.0.1:8000
    make frontend   # http://localhost:5174
    make test       # pytest, frontend build, hardhat test

Dependencies are pinned in `requirements.txt` / `requirements.lock` and the npm lockfiles.

## Online version (no backend)

`.venv/bin/python tools/export_static.py` saves the results into `frontend/public/snapshot/`. On Vercel set the root directory to `frontend`; `vercel.json` builds the saved-results site.
