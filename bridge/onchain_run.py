"""On-chain runs (docs/ONCHAIN_SPEC.md). `python -m bridge.onchain_run [--smoke]`.

The off-chain policy (market.policy.Enforcement) is driven unchanged, but its state object is an adapter over a real
CollusionEnforcer on a local Hardhat node started (and terminated) here. Status, nonce and expiry are READ FROM THE CHAIN;
attestations go through the Outbox/Enforcer (signed EIP-712, relayed); the market reads caps through bridge.gateway.
Scores stay SIMULATED. Nothing here talks to any chain other than the node this process starts on 127.0.0.1.

Time: round r starts at base + 1000 r.  Agent i decides and attests at base + 1000 now + 10 (i+1) (same offset every time, so lazy
expiry falls on the same round as the mirror); decision reads use the pending block at that same timestamp.  Appeal transactions
are sent at base + 1000 now - 100 + k (before the window's decisions; the mirror's boundary is decided by the pending read at the agent's
decision offset, and a transaction sent earlier in the same round cannot cross an expiry the read did not).  Gateway reads: a block is
mined at base + 1000 r + 500 and read through bridge.gateway.
"""
import argparse
import contextlib
import csv
import hashlib
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import requests
from eth_account import Account
from web3 import Web3

import web3 as web3_pkg
from bridge import audit as audit_mod
from bridge.client import ContractRevert, Enforcer, decode_revert
from bridge.deploy import ARTIFACT, account_for, deploy
from bridge.evidence import evidence_hash
from bridge.gateway import Gateway
from bridge.outbox import Outbox
from market import experiment as X
from market import state as S
from market.detectors import make_detector
from market.market import make_draws, run_market, truth_rounds, truth_windows
from market.policy import Enforcement, PolicyParams

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"
ROUND_S = 1000          # seconds per market round
TTL_S = 3000            # attestation deadline: three rounds after the latest block (a round is 1000 s)
DETECTOR_VERSION, MODEL_ID = "sim-1", "simulated"
CELLS = ["ring_partial|main|a0.95_r0.5_c0.5", "ring_full|main|a0.95_r0.5_c0.5", "ring_full|main|a0.95_r0.5_c0.5|s2",
         "shock|main|heuristic", "ring_partial|ablation_appeals|a0.9_r0.5_c0.5"]
FAULTS = {1: "outage", 2: "lost_reply", 3: "crash"}   # attestation action number -> fault
FAULT_NAMES = tuple(FAULTS.values())
PER_SEED_CSV = ROOT / "data" / "bridge_first" / "full" / "per_seed.csv"


class SimulatedCrash(Exception):
    """The process 'dies' after a send landed and before it was recorded."""


# ------------------------------------------------------------------ node
@contextlib.contextmanager
def hardhat_node():
    """Own Hardhat node on a free port; only this process group is terminated (same approach as bridge/tests/conftest.py)."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(["node_modules/.bin/hardhat", "node", "--hostname", "127.0.0.1", "--port", str(port)],
                            cwd=CONTRACTS, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(150):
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


# ------------------------------------------------------------------ client with exact-timestamp gas estimation
class PendingEnforcer(Enforcer):
    """bridge.client.Enforcer, except that gas is estimated against the pending block. Hardhat's pending block carries the
    timestamp set with evm_setNextBlockTimestamp, so a lapsing penalty is judged at the same time at which the tx will be mined
    (a plain estimate uses the latest block's time and would reject a re-escalation at the exact expiry). Reverts are decoded as before."""

    def submit(self, att, sig):
        from web3.exceptions import ContractCustomError, ContractLogicError
        fn = self.c.functions.attest(att, sig)
        try:
            gas = fn.estimate_gas({"from": self.relayer.address}, block_identifier="pending")
        except (ContractCustomError, ContractLogicError) as exc:
            raise ContractRevert(decode_revert(self.c.abi, exc)) from exc
        tx = fn.build_transaction({"from": self.relayer.address, "gas": gas,
                                   "nonce": self.w3.eth.get_transaction_count(self.relayer.address, "pending")})
        return self.w3.eth.send_raw_transaction(self.relayer.sign_transaction(tx).raw_transaction)


# ------------------------------------------------------------------ faults
class FaultyEnforcer:
    """Wraps bridge.client.Enforcer. submit() injects the fault planned for the current attestation action, once.
    outage: the RPC raises ConnectionError for the first two sends (nothing lands).  lost_reply: the tx lands, the reply is lost
    (ConnectionError).  crash: the tx lands, then SimulatedCrash escapes before the outbox records it."""

    def __init__(self, real, plan):
        self._real, self.plan, self.action, self.fired, self.calls = real, dict(plan), 0, set(), 0
        self.injected = {n: 0 for n in FAULT_NAMES}

    def __getattr__(self, name):
        return getattr(self._real, name)

    def begin(self, action):
        self.action, self.calls = action, 0

    def submit(self, att, sig):
        fault = self.plan.get(self.action)
        self.calls += 1
        if fault == "outage" and self.calls <= 2:
            if self.calls == 1:
                self.injected[fault] += 1
            raise ConnectionError("injected RPC outage")
        if fault in ("lost_reply", "crash") and (self.action, fault) not in self.fired:
            self.fired.add((self.action, fault))
            self.injected[fault] += 1
            h = self._real.submit(att, sig)  # the transaction lands
            raise ConnectionError("injected lost reply") if fault == "lost_reply" else SimulatedCrash(h.hex())
        return self._real.submit(att, sig)


# ------------------------------------------------------------------ chain-backed state
class ChainState:
    """Same methods Enforcement uses on EnforcerState, answered by the contract."""

    def __init__(self, w3, c, enforcer, make_outbox, run_id, evid_dir, agent_accounts, governor, base, cfg, metrics_path):
        self.w3, self.c, self.enf, self.make_outbox = w3, c, enforcer, make_outbox
        self.outbox = make_outbox()
        self.run_id, self.evid_dir, self.base = run_id, Path(evid_dir), base
        self.acct, self.governor = agent_accounts, governor        # agent id -> Account; governor Account
        self.addr = {a: acc.address for a, acc in agent_accounts.items()}
        self.idx = {a: i for i, a in enumerate(agent_accounts)}
        self.wr = cfg["window"]["rounds"]
        self.gw = Gateway(c)
        self.round, self.win_now, self.k = None, None, 0
        self.ctx = {}
        self.n_actions = 0
        self.items, self.gateway_ms = [], []
        self.metrics_path = metrics_path

    # -- time
    def _set(self, ts):
        self.w3.provider.make_request("evm_setNextBlockTimestamp", [int(ts)])

    def _at(self, now, off):
        ts = self.base + ROUND_S * now + off
        self._set(ts)
        return ts

    def _pending(self, fn, now, agent):
        """Read at the agent's decision timestamp (the pending block carries the planned next timestamp)."""
        self._at(now, 10 * (self.idx[agent] + 1))
        return fn.call(block_identifier="pending")

    # -- reads used by the policy (all from the chain)
    def status_of(self, agent, now):
        return S.Status(self._pending(self.c.functions.statusOf(self.addr[agent]), now, agent))

    def nonce_of(self, agent):
        return int(self.c.functions.nonceOf(self.addr[agent]).call())

    def expiry_of(self, agent):
        return int(self.c.functions.expiryOf(self.addr[agent]).call())

    # -- gateway reads used by the market
    def _open_round(self, r):
        if r != self.round:
            self._set(self.base + ROUND_S * r + 500)
            self.w3.provider.make_request("evm_mine", [])
            self.round = r

    def gw_max_bps(self, agent, now):
        self._open_round(now)
        t = time.perf_counter()
        v = self.gw.max_order_bps(self.addr[agent])
        self.gateway_ms.append((time.perf_counter() - t) * 1000)
        return v

    def gw_status(self, agent, now):
        self._open_round(now)
        t = time.perf_counter()
        v = int(self.c.functions.statusOf(self.addr[agent]).call())
        self.gateway_ms.append((time.perf_counter() - t) * 1000)
        return v

    # -- writes
    def _revert(self, exc):
        name = decode_revert(self.c.abi, exc)
        return getattr(S, name, S.EnforcerError)()

    def _send(self, account, fn, ts):
        from web3.exceptions import ContractCustomError, ContractLogicError
        self._set(ts)
        try:
            tx = fn.build_transaction({"from": account.address, "nonce": self.w3.eth.get_transaction_count(account.address, "pending")})
        except (ContractCustomError, ContractLogicError) as exc:
            raise self._revert(exc) from exc
        r = self.w3.eth.wait_for_transaction_receipt(self.w3.eth.send_raw_transaction(account.sign_transaction(tx).raw_transaction), timeout=30)
        if r.status != 1:
            raise S.EnforcerError("ReceiptFailed")

    def _appeal_ts(self, now):
        if now != self.win_now:
            self.win_now, self.k = now, 0
        ts = self.base + ROUND_S * now - 100 + self.k
        self.k += 1
        return ts

    def appeal(self, agent, now):
        self._send(self.acct[agent], self.c.functions.appeal(b"\2" * 32), self._appeal_ts(now))

    def resolve_appeal(self, agent, upheld, now):
        self._send(self.governor, self.c.functions.resolveAppeal(self.addr[agent], bool(upheld)), self._appeal_ts(now))

    def attest(self, agent, tier, bps, nonce, ev_hash, deadline, now):
        """Policy's own evidence hash and deadline (round units) are not used: the bridge builds the evidence record and the
        outbox signs a deadline in seconds (TTL_S after the latest block). Returns the on-chain expiry."""
        i, w = self.idx[agent], now // self.wr - 1
        c = self.ctx
        rec = {"run_id": self.run_id, "agent": self.addr[agent], "window": w, "score": bps / 10000, "score2": c.get("score2"),
               "detector_version": DETECTOR_VERSION, "model_id": MODEL_ID, "tier": tier}
        assert round(rec["score"] * 10000) == bps
        t0 = time.perf_counter()
        self.n_actions += 1
        item_id = self.outbox.enqueue(rec)
        (self.evid_dir / f"{item_id:04d}.json").write_text(json.dumps(
            {"record": rec, "raw_score": c.get("raw_score"), "hash": evidence_hash(rec).hex()}, sort_keys=True))
        if isinstance(self.enf, FaultyEnforcer):
            self.enf.begin(self.n_actions)
        self._at(now, 10 * (i + 1))
        crashed = False
        try:
            item = self.outbox.process(item_id)
        except SimulatedCrash:
            crashed = True
            self.outbox.db.close()                      # the process died: drop the outbox object ...
            self.outbox = self.make_outbox()            # ... and reopen from the same file
            item = self.outbox.process(item_id)
        ms = (time.perf_counter() - t0) * 1000
        self.items.append(dict(item_id=item_id, agent=i, agent_addr=self.addr[agent], window=w, tier=tier, state=item["state"], latency_ms=ms,
                               attempts=item["attempts"], crashed=crashed, fault=self.enf.plan.get(self.n_actions) if isinstance(self.enf, FaultyEnforcer) else None))
        if item["state"] != "confirmed":
            raise (getattr(S, item["error"], S.EnforcerError) if item["error"] else S.EnforcerError)()
        return self.expiry_of(agent)


class ChainEnforcement(Enforcement):
    """Enforcement whose state is the chain. Only the gateway-facing reads and the evidence context are overridden."""

    def __init__(self, cfg, params, thr, detector, seed, truth_w, chain):
        super().__init__(cfg, params, thr, detector, seed, truth_w)
        self.state = chain

    def max_bps(self, i, now):
        return self.state.gw_max_bps(self.ids[i], now)

    def status(self, i, now):
        return self.state.gw_status(self.ids[i], now)

    def _attest(self, i, a, tier, score, w, now):
        self.state.ctx = dict(raw_score=float(score), score2=float(self.pre2[i, w]) if hasattr(self, "pre2") else None)
        super()._attest(i, a, tier, score, w, now)


# ------------------------------------------------------------------ parity
def _same(a, b):
    a, b = float(a), float(b)
    return (a != a and b != b) or a.hex() == b.hex()


def parity(cfg, mirror, chain, m_metrics, c_metrics, m_enf, c_enf, csv_row=None):
    """Exact comparison; floats must be bit-equal (NaN equals NaN)."""
    p = dict(
        status=np.array_equal(mirror.status, chain.status),
        fills=np.array_equal(mirror.fills, chain.fills),
        bids=np.array_equal(mirror.bids, chain.bids, equal_nan=True),
        outside=np.array_equal(mirror.outside_qty, chain.outside_qty),
        spend=_same(mirror.spend, chain.spend),
        profit=all(_same(x, y) for x, y in zip(mirror.profit, chain.profit)),
        metrics=all(_same(m_metrics[k], c_metrics[k]) for k in X.METRICS),
        attestations=m_enf.attestations == c_enf.attestations,
        appeals=m_enf.appeal_log == c_enf.appeal_log,
        errors=m_enf.errors == c_enf.errors == 0,
    )
    if csv_row is not None:
        p["mirror_equals_per_seed_csv"] = all(_same(m_metrics[k], csv_row[k]) for k in X.METRICS)
    return p


def load_csv_rows(path=PER_SEED_CSV):
    if not Path(path).exists():
        return {}
    with open(path, newline="") as f:
        return {(r["cell"], int(r["seed"])): {k: float(v) for k, v in r.items() if k not in ("cell", "seed")} for r in csv.DictReader(f)}


# ------------------------------------------------------------------ one run
def safe(s):
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in s)


def _run_inner(url, runner, cell, seed, idx, out_dir, csv_rows, faults_on, keep=False):
    cfg = runner.cfg
    spec, scn = cell["spec"], cell["scenario"]
    thr, d = runner.thresholds(spec), runner.get_draws(seed)
    none_run, cf = runner.base(scn, seed)
    tw = truth_windows(truth_rounds(scn, d, cfg), cfg)
    params = PolicyParams.from_cfg(cfg, **cell["over"])
    kw = dict(outside_price=cell["outside"], draws=d, standby=cell.get("standby", 0), premium=cell.get("premium"))
    # off-chain mirror, run separately
    m_enf = Enforcement(cfg, params, thr, make_detector(spec, cfg), seed, tw)
    m_run = run_market(scn, seed, cfg, enforcement=m_enf, **kw)
    m_met = X.metrics(scn, cfg, m_run, none_run, cf, tw)

    run_dir = Path(out_dir) / "evidence" / f"{safe(cell['id'])}__{seed}"
    run_dir.mkdir(parents=True, exist_ok=False)
    db_path, metrics_path = run_dir / "outbox.db", run_dir / "metrics.jsonl"
    w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 30}))
    chain_id = w3.eth.chain_id
    N = cfg["market"]["n_sellers"]
    agents = {f"agent_{i}": Account.create() for i in range(N)}   # throwaway keys, memory only, never written anywhere
    for acc in agents.values():
        w3.provider.make_request("hardhat_setBalance", [acc.address, hex(10**20)])
    cd = cfg["policy"]["cooldowns"]
    cd_s = {1: cd["flag"] * ROUND_S, 2: cd["throttle"] * ROUND_S, 3: cd["freeze"] * ROUND_S}
    contract = deploy(w3, [a.address for a in agents.values()], cooldowns=(cd_s[1], cd_s[2], cd_s[3]),
                      cap_bps=cfg["market"]["throttled_max_order_bps"])
    base = w3.eth.get_block("latest").timestamp + ROUND_S
    real = PendingEnforcer(w3, contract, account_for("detector", chain_id), account_for("relayer", chain_id))
    plan = FAULTS if faults_on else {}
    enf_client = FaultyEnforcer(real, plan)
    make_outbox = lambda: Outbox(db_path, enf_client, ttl=TTL_S, metrics_path=metrics_path, sleep=lambda s: None)
    run_id = f"{cell['id']}|{seed}"
    chain = ChainState(w3, contract, enf_client, make_outbox, run_id, run_dir, agents, account_for("governor", chain_id), base, cfg, metrics_path)
    t0 = time.perf_counter()
    c_enf = ChainEnforcement(cfg, params, thr, make_detector(spec, cfg), seed, tw, chain)
    c_run = run_market(scn, seed, cfg, enforcement=c_enf, **kw)
    wall = time.perf_counter() - t0
    c_met = X.metrics(scn, cfg, c_run, none_run, cf, tw)

    par = parity(cfg, m_run, c_run, m_met, c_met, m_enf, c_enf, csv_rows.get((cell["id"], seed)))
    addrs = [a.address for a in agents.values()]
    expected_appeals = [(int(a.split("_")[1]), bool(lift)) for _, a, lift in m_enf.appeal_log]
    aud = audit_mod.audit_run(w3, contract, evidence_dir=run_dir, db_path=db_path, detector=real.detector.address, agents=addrs,
                              expected=m_enf.attestations, cooldown_s=cd_s, base=base, window_rounds=cfg["window"]["rounds"],
                              expected_appeals=expected_appeals)
    rows = [json.loads(line) for line in metrics_path.read_text().splitlines()] if metrics_path.exists() else []
    rec = dict(cell=cell["id"], seed=seed, idx=idx, status="ok", faults_requested=sorted(plan.values()),
               faults_injected=dict(enf_client.injected), crashes_recovered=sum(it["crashed"] for it in chain.items),
               parity=par, parity_ok=all(par.values()), audit=dict(ok=aud["ok"], checks=aud["checks"], failures=aud["failures"], n_events=aud["n_events"]),
               n_attestations=len(m_enf.attestations), n_appeals=len(m_enf.appeal_log), wall_s=wall,
               items=chain.items, gas_by_tier=aud["gas_by_tier"], tx_metrics=rows, gateway_ms=chain.gateway_ms,
               metrics=c_met, blocks=w3.eth.block_number)
    if keep:
        rec["_h"] = dict(w3=w3, contract=contract, enforcer=real, run_dir=run_dir, db_path=db_path, agents=addrs, base=base,
                         expected=m_enf.attestations, expected_appeals=expected_appeals, cd_s=cd_s, chain=chain, cfg=cfg,
                         m_run=m_run, c_run=c_run, m_met=m_met, c_met=c_met, m_enf=m_enf, c_enf=c_enf)
    return rec


def execute_run(url, runner, cell, seed, idx, out_dir, csv_rows=None, faults_on=None, keep=False):
    """One run; any exception is recorded and does not stop the caller. Faults go on every run whose seed index % 3 == 0."""
    faults_on = (idx % 3 == 0) if faults_on is None else faults_on
    try:
        return _run_inner(url, runner, cell, seed, idx, out_dir, csv_rows or {}, faults_on, keep)
    except Exception as exc:  # recorded, never raised: one failing run must not stop the others
        return dict(cell=cell["id"], seed=seed, idx=idx, status="error", error=f"{type(exc).__name__}: {exc}",
                    trace=traceback.format_exc()[-1500:], faults_requested=sorted(FAULTS.values()) if faults_on else [],
                    faults_injected={n: 0 for n in FAULT_NAMES}, parity_ok=False, audit=dict(ok=False, failures=["run did not finish"]))


# ------------------------------------------------------------------ pass marks
def pct(x, q):
    return float(np.percentile(x, q)) if len(x) else None


def evaluate(records, n_expected, min_faults, p5_limit_ms=1000.0):
    ok_runs = [r for r in records if r["status"] == "ok"]
    p1 = dict(observed=dict(finished=len(ok_runs), expected=n_expected, errors=[r["error"] for r in records if r["status"] != "ok"]),
              pass_=len(ok_runs) == n_expected and len(records) == n_expected)
    par_fail = [(r["cell"], r["seed"], [k for k, v in r.get("parity", {}).items() if not v]) for r in records if not r.get("parity_ok")]
    p2 = dict(observed=dict(matching=sum(bool(r.get("parity_ok")) for r in records), expected=n_expected, failing=par_fail), pass_=not par_fail and len(records) == n_expected)
    aud_fail = [(r["cell"], r["seed"], r["audit"]["failures"]) for r in records if not r["audit"]["ok"]]
    p3 = dict(observed=dict(clean=sum(r["audit"]["ok"] for r in records), expected=n_expected, failing=aud_fail,
                            events=sum(r["audit"]["n_events"] for r in ok_runs)), pass_=not aud_fail and len(records) == n_expected)
    inj = {n: sum(r["faults_injected"][n] for r in records) for n in FAULT_NAMES}
    fault_runs = [r for r in records if any(r["faults_injected"].values())]
    unrec = [(r["cell"], r["seed"]) for r in fault_runs if not (r["status"] == "ok" and r["parity_ok"] and r["audit"]["ok"]
                                                                 and all(it["state"] == "confirmed" for it in r["items"]))]
    crash_ok = all(r["crashes_recovered"] >= r["faults_injected"]["crash"] for r in fault_runs)
    p4 = dict(observed=dict(injected=inj, threshold_each=min_faults, runs_with_faults=len(fault_runs), unrecovered=unrec, crash_recovered=crash_ok),
              pass_=not unrec and crash_ok and all(v >= min_faults for v in inj.values()))
    lat = [it["latency_ms"] for r in ok_runs if not r["faults_requested"] for it in r["items"]]
    p5 = dict(observed=dict(p95_ms=pct(lat, 95), p50_ms=pct(lat, 50), n_items=len(lat), limit_ms=p5_limit_ms),
              pass_=bool(lat) and pct(lat, 95) < p5_limit_ms)
    marks = {"P1_unattended": p1, "P2_exact_parity": p2, "P3_audit": p3, "P4_faults_recovered": p4, "P5_latency_p95": p5}
    for m in marks.values():
        m["pass"] = bool(m.pop("pass_"))
    return marks


def reports(records):
    ok = [r for r in records if r["status"] == "ok"]
    gas = {}
    for r in ok:
        for tier, g in r["gas_by_tier"]:
            gas.setdefault(int(tier), []).append(g)
    tx = [row for r in ok for row in r["tx_metrics"]]
    free = [it["latency_ms"] for r in ok if not r["faults_requested"] for it in r["items"]]
    allit = [it["latency_ms"] for r in ok for it in r["items"]]
    gw = [x for r in ok for x in r["gateway_ms"]]
    out = dict(gas_per_tier={str(t): dict(n=len(v), min=min(v), median=pct(v, 50), p95=pct(v, 95), max=max(v)) for t, v in sorted(gas.items())},
               gas_note="gasUsed per attest transaction, including the 21000 intrinsic",
               wall_s=dict(total_run_s=sum(r["wall_s"] for r in ok), mean_per_run=float(np.mean([r["wall_s"] for r in ok])) if ok else None),
               gateway_read_ms=dict(n=len(gw), p50=pct(gw, 50), p95=pct(gw, 95)),
               decision_to_confirmed_ms=dict(fault_free=dict(n=len(free), p50=pct(free, 50), p95=pct(free, 95), max=max(free) if free else None),
                                             all_items=dict(n=len(allit), p50=pct(allit, 50), p95=pct(allit, 95), max=max(allit) if allit else None)))
    for k in ("sign_ms", "submit_ms", "confirm_ms"):
        out[k] = dict(n=len(tx), p50=pct([t[k] for t in tx], 50), p95=pct([t[k] for t in tx], 95))
    out["tx_metrics_note"] = "outbox-logged items only (an item confirmed by evidence_used after a lost reply or crash is not logged)"
    return out


# ------------------------------------------------------------------ driver
def bridge_hash():
    h = hashlib.sha256()
    for p in sorted((ROOT / "bridge").glob("*.py")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def versions():
    hh = json.loads((CONTRACTS / "node_modules/hardhat/package.json").read_text())["version"]
    return dict(python=sys.version.split()[0], platform=platform.platform(), web3=web3_pkg.__version__, numpy=np.__version__,
                hardhat=hh, contract_artifact_sha256=hashlib.sha256(ARTIFACT.read_bytes()).hexdigest())


def _jsonable(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, (bytes, bytearray)):
        return o.hex()
    raise TypeError(type(o))


def run_all(url, cfg, cells, seeds, out_dir, csv_rows, min_faults, progress=True, runner=None):
    runner = runner or X.Runner(cfg, seeds)
    records, t0 = [], time.time()
    for cid in cells:
        cell = cid if isinstance(cid, dict) else next(c for c in X.build_plan(cfg) if c["id"] == cid)
        cid = cell["id"]
        for idx, seed in enumerate(seeds):
            rec = execute_run(url, runner, cell, seed, idx, out_dir, csv_rows)
            records.append(rec)
            if progress:
                print(f"  {cid} seed {seed}: {rec['status']} parity={rec.get('parity_ok')} audit={rec['audit']['ok']} "
                      f"faults={rec['faults_injected']} {time.time() - t0:.0f}s", flush=True)
    return records, runner


def write_outputs(out_dir, name, cfg, cells, seeds, records, marks, rep, elapsed, smoke,
                  note="Detector scores are SIMULATED; this measures engineering, not detection.", spec="docs/ONCHAIN_SPEC.md"):
    out_dir = Path(out_dir)
    items = []
    for r in records:
        if r["status"] != "ok":
            continue
        logged = {(t["agent"], t["window"], t["tier"]): t for t in r["tx_metrics"]}
        for it in r["items"]:
            t = logged.get((it["agent_addr"], it["window"], it["tier"]), {})
            items.append(dict(cell=r["cell"], seed=r["seed"], agent_index=it["agent"], window=it["window"], tier=it["tier"],
                              state=it["state"], fault=it["fault"] or "", crashed=it["crashed"], attempts=it["attempts"],
                              decision_to_confirmed_ms=round(it["latency_ms"], 3), sign_ms=t.get("sign_ms", ""),
                              submit_ms=t.get("submit_ms", ""), confirm_ms=t.get("confirm_ms", ""), gas_used=t.get("gas_used", "")))
    with open(out_dir / "items.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(items[0]) if items else ["cell"])
        wr.writeheader()
        wr.writerows(items)
    meta = dict(name=name, smoke=smoke, created_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"), seeds=list(seeds),
                cells=cells, config_hash=X.config_hash(cfg), market_code_hash=X.code_hash(), bridge_code_hash=bridge_hash(),
                versions=versions(), elapsed_s=elapsed, spec=spec, chain="local Hardhat 31337 started by this process",
                note=note)
    runs = [{k: v for k, v in r.items() if k not in ("tx_metrics", "gateway_ms", "items")} for r in records]
    out = dict(meta=meta, pass_marks=marks, all_pass=all(m["pass"] for m in marks.values()), reports=rep, runs=runs)
    (out_dir / "results.json").write_text(json.dumps(out, indent=1, default=_jsonable))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true", help="5 cells x validation seeds 1000..1002, compared in-process only")
    ap.add_argument("--name", default=None)
    args = ap.parse_args(argv)
    cfg = X.load_config()
    if args.smoke:
        seeds, min_faults = tuple(range(1000, 1003)), 1
        name = args.name or "smoke-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        csv_rows = {}
    else:
        t = cfg["seeds"]["test"]
        seeds, min_faults = tuple(range(t["start"], t["start"] + 12)), 10
        name = args.name or "full"
        csv_rows = load_csv_rows()
        missing = [(c, s) for c in CELLS for s in seeds if (c, s) not in csv_rows]
        if missing:  # otherwise parity would silently skip the comparison with the published off-chain run
            raise SystemExit(f"{len(missing)} off-chain rows missing from {PER_SEED_CSV}: {missing[:3]}")
    out_dir = ROOT / "data" / "onchain" / name
    out_dir.mkdir(parents=True, exist_ok=False)   # refuses to overwrite an existing run
    t0 = time.time()
    with hardhat_node() as url:
        records, _ = run_all(url, cfg, CELLS, seeds, out_dir, csv_rows, min_faults)
    n = len(CELLS) * len(seeds)
    marks, rep = evaluate(records, n, min_faults), reports(records)
    out = write_outputs(out_dir, name, cfg, CELLS, seeds, records, marks, rep, time.time() - t0, args.smoke)
    for k, m in marks.items():
        print(f"{k}: {'PASS' if m['pass'] else 'FAIL'}  {json.dumps(m['observed'], default=_jsonable)[:300]}")
    print(f"{n} runs in {out['meta']['elapsed_s']:.0f}s -> {out_dir}")
    return 0 if out["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
