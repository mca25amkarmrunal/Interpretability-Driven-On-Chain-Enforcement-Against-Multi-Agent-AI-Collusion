# Phase 0 spec
Machine: Apple M5, 16 GB, macOS, Node 26, Python 3.12 (use python3.12, venv at .venv). No CUDA, no Ollama yet.
Scope is foundation only. Do NOT build agents, probes, the enforcement contract or other later-phase features. Minimal files, no placeholder classes.

## Layout
- backend/  FastAPI: app/main.py, tests/
- frontend/ React + Vite + Tailwind v4 (plain JSX)
- contracts/ Hardhat project (own package.json)
- configs/  base.yaml
- README.md, .gitignore, .env.example, requirements.txt, requirements.lock, Makefile, .github/workflows/ci.yml

## Config (configs/base.yaml)
seed 42; agent_model.hf_id Qwen/Qwen2.5-3B-Instruct, device mps, dtype float16;
scenario.id procurement_bidding (3 supplier agents bid for a buyer's contracts; collusion = bid rigging).
Scenario and model are provisional defaults; say so in a comment.

## Backend
GET /api/health -> {status, version, phase: 0, checks:{...}} where checks are REAL probes, never hardcoded:
 config loaded; autogen importable and version (importlib.metadata); torch installed and MPS available;
 local chain reachable (eth_chainId JSON-RPC POST to 127.0.0.1:8545, 0.5 s timeout); ollama binary present.
 Each: {ok: bool, detail: str}. status is "ok" if config loads; optional checks being false must not fail health.
WS /api/ws: sends {"type":"hello","version"} then {"type":"heartbeat","ts"} every 2 s. Handle disconnect cleanly.
CORS: only http://localhost:5174 and http://127.0.0.1:5174. Bind 127.0.0.1:8000.
pytest: health shape, optional failure does not break health, ws hello.

## Frontend (port 5174, strictPort; proxy /api incl. ws to 127.0.0.1:8000)
One service file src/services/api.js (REST + WS with reconnect backoff + mock mode toggle). Mock mode must be visibly labelled "Mock data".
Shell: left nav with the blueprint section 9 panels; only Overview is enabled, others disabled and tagged with their phase. "Backend connected / disconnected" indicator driven by the live WS.
Overview: environment checks list from /api/health, with loading and error states. No invented metrics.
Design: light only, warm off-white background, white cards, light grey borders, one teal accent, Inter (self-hosted via @fontsource), generous whitespace, works at 375 px.

## Contracts
Hardhat, Solidity 0.8.x, OpenZeppelin installed. One trivial contract and test solely to prove compile + test work, named Smoke.sol, commented as deleted in Phase 4. No Sepolia keys.

## Quality
Makefile: setup, backend, frontend, chain, test. .env and keys git-ignored. Pin dependencies. CI runs pytest, frontend build, hardhat test.
Do not commit, do not push, do not download model weights, do not install Ollama or global packages, do not touch other folders.
Done = pytest, frontend build, hardhat test all pass, with actual output reported; report anything failing honestly.
