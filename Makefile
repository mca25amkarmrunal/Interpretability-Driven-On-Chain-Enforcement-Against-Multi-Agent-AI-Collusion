PY := .venv/bin

.PHONY: pilot-menu pilot-menu-report setup backend frontend chain test pilot pilot-report colab experiment experiment-smoke

setup:
	python3.12 -m venv .venv
	$(PY)/pip install -r requirements.lock
	cd frontend && npm ci
	cd contracts && npm ci

backend:
	$(PY)/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000

frontend:
	cd frontend && npm run dev

chain:
	cd contracts && npm run node

pilot:
	$(PY)/python -m simulation.run

pilot-report:
	$(PY)/python -m simulation.analyze

test:
	$(PY)/pytest
	cd frontend && npm run build
	cd contracts && npx hardhat test

colab:
	$(PY)/python tools/make_notebook.py

pilot-menu:
	$(PY)/python -m simulation.menu

pilot-menu-report:
	$(PY)/python -m simulation.menu_report

experiment:
	$(PY)/python -m market.experiment

experiment-smoke:
	$(PY)/python -m market.experiment --smoke

.PHONY: onchain onchain-smoke
onchain:
	$(PY)/python -m bridge.onchain_run

onchain-smoke:
	$(PY)/python -m bridge.onchain_run --smoke
