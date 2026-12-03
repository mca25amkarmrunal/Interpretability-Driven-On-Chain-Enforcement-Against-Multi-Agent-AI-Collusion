import os
import signal
import socket
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from eth_account import Account
from web3 import Web3

from bridge.client import Enforcer
from bridge.deploy import account_for, deploy
from bridge.outbox import Outbox

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"


class FlakyProvider(Web3.HTTPProvider):
    """Real provider that raises ConnectionError for the next `fails` requests (simulates the RPC being down)."""
    fails = 0

    def make_request(self, method, params):
        if self.fails > 0:
            self.fails -= 1
            raise ConnectionError("simulated RPC outage")
        return super().make_request(method, params)


@pytest.fixture(scope="session")
def node_url():
    """Own Hardhat node on a free port; only this process group is terminated."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(["node_modules/.bin/hardhat", "node", "--hostname", "127.0.0.1", "--port", str(port)],
                            cwd=CONTRACTS, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                requests.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []}, timeout=1)
                break
            except requests.RequestException:
                time.sleep(0.2)
        else:
            raise RuntimeError("hardhat node did not start")
        yield url
    finally:
        os.killpg(proc.pid, signal.SIGTERM)  # pid == its own process group id (start_new_session)
        proc.wait(timeout=10)


@pytest.fixture
def env(node_url, tmp_path):
    """Fresh contract per test on the shared node, with two registered agents and a bridge outbox."""
    provider = FlakyProvider(node_url)
    w3 = Web3(provider)
    agents = [Account.create().address for _ in range(2)]
    c = deploy(w3, agents)
    chain_id = w3.eth.chain_id
    enforcer = Enforcer(w3, c, account_for("detector", chain_id), account_for("relayer", chain_id))
    metrics = tmp_path / "metrics.jsonl"
    outbox = Outbox(tmp_path / "outbox.db", enforcer, metrics_path=metrics, sleep=lambda s: None)
    n = iter(range(10**6))

    def record(agent=agents[0], tier=1, window=None, run_id="run1", score=0.9):
        return {"run_id": run_id, "agent": agent, "window": next(n) if window is None else window, "score": score,
                "score2": 0.8, "detector_version": "v1", "model_id": "sim", "tier": tier}

    def advance(seconds):
        w3.provider.make_request("evm_increaseTime", [seconds])
        w3.provider.make_request("evm_mine", [])

    return SimpleNamespace(w3=w3, provider=provider, c=c, agents=agents, enforcer=enforcer, outbox=outbox,
                           metrics=metrics, record=record, advance=advance, tmp=tmp_path, url=node_url)
