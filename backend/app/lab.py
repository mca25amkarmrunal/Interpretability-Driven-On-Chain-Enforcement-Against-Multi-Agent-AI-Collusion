"""Lab API for the dashboard (docs/DASHBOARD_SPEC.md, API section). Prefix /api/lab.

Recorded traces are recomputed by the deterministic off-chain engine (market.*) and joined to the stored on-chain rows
(outbox.db, evidence/*.json, items.csv, results.json) by (agent index, window, tier). If any join fails: HTTP 500, never a
partial trace. Detector scores are SIMULATED. No private key is read, stored or returned (only public addresses).

Format notes: hashes, signatures and tx hashes are 0x-prefixed lowercase hex; addresses are checksummed; NaN becomes null.
"""
import csv
import json
import math
import sqlite3
import sys
import threading
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from fastapi import APIRouter, HTTPException  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from bridge import onchain_run as O  # noqa: E402
from bridge.evidence import evidence_hash  # noqa: E402
from market import experiment as X  # noqa: E402
from market.detectors import make_detector  # noqa: E402
from market.market import make_draws, ring_members, run_market, truth_rounds, truth_windows  # noqa: E402
from market.policy import Enforcement, PolicyParams  # noqa: E402
from market.replay import SCORES  # noqa: E402

router = APIRouter(prefix="/api/lab", tags=["lab"])

DATA = ROOT / "data"
ONCHAIN_FULL = DATA / "onchain" / "full"
BRIDGE_FULL = DATA / "bridge_first" / "full" / "results.json"
PILOTS = Path(__file__).with_name("pilots.json")
SEEDS = tuple(range(2000, 2012))
LOCAL_CHAIN_ID = 31337

SCENARIOS = [
    ("partial_ring", "Partial ring"),
    ("full_ring", "Full ring"),
    ("full_ring_backups", "Full ring + backups"),
    ("cost_shock", "Cost shock"),
    ("partial_ring_appeals", "Partial ring + appeals"),
]
SCENARIO_CELL = {sid: cell for (sid, _), cell in zip(SCENARIOS, O.CELLS)}
SCENARIO_LABEL = dict(SCENARIOS)
ENGINE_SCENARIOS = {"competitive": "Competitive", "shock": "Cost shock", "ring_partial": "Partial ring", "ring_full": "Full ring"}
ID_TO_ENGINE = {"partial_ring": "ring_partial", "full_ring": "ring_full", "full_ring_backups": "ring_full",
                "cost_shock": "shock", "partial_ring_appeals": "ring_partial"}
SABOTAGE = ["Cooldown one round longer", "Cooldown one second longer", "Cap one percent higher", "Gateway ignoring the chain",
            "No evidence check under faults", "Throttle sent as flag", "Appeals always denied"]   # docs/ONCHAIN_RESULTS.md


class JoinError(RuntimeError):
    pass


# ------------------------------------------------------------------ helpers
def clean(o):
    """JSON-safe: NaN/inf -> None, numpy -> python, bytes -> 0x hex."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return clean(o.tolist())
    if isinstance(o, np.generic):
        return clean(o.item())
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, (bytes, bytearray)):
        return "0x" + bytes(o).hex()
    return o


def reply(o, status=200):
    return JSONResponse(clean(o), status_code=status)


def h0x(s):
    if s is None:
        return None
    s = str(s)
    return s if s.startswith("0x") else "0x" + s


@lru_cache(maxsize=1)
def cfg():
    return X.load_config()


@lru_cache(maxsize=1)
def runner():
    return X.Runner(cfg(), ())


@lru_cache(maxsize=1)
def plan():
    return {c["id"]: c for c in X.build_plan(cfg())}


@lru_cache(maxsize=1)
def detector_address():
    """Public address of the detector role on the local test chain (Hardhat's published mnemonic); the key is never kept."""
    from bridge.deploy import HARDHAT_MNEMONIC, ROLE_INDEX
    from eth_account import Account
    Account.enable_unaudited_hdwallet_features()
    return Account.from_mnemonic(HARDHAT_MNEMONIC, account_path=f"m/44'/60'/0'/0/{ROLE_INDEX['detector']}").address


@lru_cache(maxsize=128)
def thresholds(kind, auroc, rho, corr, pos=None, second=None):
    return runner().thresholds(_spec_of(kind, auroc, rho, corr, pos, second))


def _spec_of(kind, auroc, rho, corr, pos=None, second=None):
    spec = dict(kind=kind, auroc=auroc, rho=rho, corr=corr)
    return dict(spec, pos=pos, second=second, drop=None) if kind == "replay" else spec


# ------------------------------------------------------------------ recorded data (immutable files)
@lru_cache(maxsize=1)
def onchain_results():
    d = json.loads((ONCHAIN_FULL / "results.json").read_text())
    return d, {(r["cell"], r["seed"]): r for r in d["runs"]}


@lru_cache(maxsize=1)
def onchain_items():
    out = {}
    _, runs = onchain_results()
    with open(ONCHAIN_FULL / "items.csv", newline="") as f:
        for r in csv.DictReader(f):
            k = (r["cell"], int(r["seed"]))
            # the runner labelled actions 1-3 of EVERY run with a fault name; only runs that requested faults really had them
            fault = (r["fault"] or None) if runs[k]["faults_requested"] else None
            out.setdefault(k, []).append(dict(
                agent_index=int(r["agent_index"]), window=int(r["window"]), tier=int(r["tier"]), state=r["state"],
                fault=fault, attempts=int(r["attempts"]), latency_ms=float(r["decision_to_confirmed_ms"]),
                gas=int(r["gas_used"]) if r["gas_used"] != "" else None))
    return out


@lru_cache(maxsize=1)
def bridge_results():
    return json.loads(BRIDGE_FULL.read_text())


# ------------------------------------------------------------------ engine
def _row_spend(run, outside, qty):
    b = np.nan_to_num(run.bids)
    s = (run.fills * b).sum(axis=1) + run.outside_qty * outside
    if run.standby_fills is not None and run.standby_fills.shape[1]:
        s = s + (run.standby_fills * np.nan_to_num(run.standby_bids)).sum(axis=1)
    return s


def _cell_for(scn, spec, standby, outside, appeals):
    over = dict(appeals=True) if appeals else {}
    premium = None
    cid = X.cell_id(scn, "custom", spec, outside, standby, premium)
    if appeals:
        cid += "|appeals"
    return dict(id=cid, scenario=scn, spec=spec, over=over, outside=outside, group="custom", standby=standby, premium=premium)


def _thr(spec):
    return thresholds(spec["kind"], spec["auroc"], spec["rho"], spec["corr"], spec.get("pos"), spec.get("second"))


def bundle(cell, seed, c_run=None, c_enf=None):
    """Engine pieces for one trace. c_run/c_enf: the chain-driven run and its Enforcement (on-chain source); else computed here."""
    c = cfg()
    scn, spec = cell["scenario"], cell["spec"]
    d = make_draws(seed, c)
    outside = cell["outside"] or c["market"]["outside_price"]
    # no-enforcement and honest counterfactual use the same outside price as the enforced run
    none_run = run_market(scn, seed, c, draws=d, outside_price=outside)
    cf = run_market(scn, seed, c, force_honest=True, draws=d, outside_price=outside)
    tw = truth_windows(truth_rounds(scn, d, c), c)
    thr = _thr(spec)
    if c_run is None:
        c_enf = Enforcement(c, PolicyParams.from_cfg(c, **cell["over"]), thr, make_detector(spec, c), seed, tw)
        c_run = run_market(scn, seed, c, enforcement=c_enf, outside_price=outside, draws=d,
                           standby=cell.get("standby", 0), premium=cell.get("premium"))
    return dict(cfg=c, cell=cell, seed=seed, draws=d, none=none_run, cf=cf, run=c_run, enf=c_enf, tw=tw, thr=thr, outside=outside)


# ------------------------------------------------------------------ evidence join
def load_outbox(run_dir):
    """Stored on-chain rows of one run: outbox rows by id plus the evidence files with the same id."""
    run_dir = Path(run_dir)
    db = sqlite3.connect(f"file:{run_dir / 'outbox.db'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    rows = [dict(r) for r in db.execute("SELECT * FROM outbox ORDER BY id")]
    db.close()
    for r in rows:
        f = run_dir / f"{r['id']:04d}.json"
        if not f.exists():
            raise JoinError(f"evidence file {f.name} missing in {run_dir.name}")
        r["file"] = json.loads(f.read_text())
    return rows


def join_actions(b, rows, items, gas_by_tier, blocks=None):
    """Join engine attestations to stored rows by (agent index, window, tier). Returns {(i, w, tier): chain/evidence dict}."""
    att = b["enf"].attestations
    if not (len(att) == len(rows) == len(items) == len(gas_by_tier)):
        raise JoinError(f"counts differ: engine {len(att)}, outbox {len(rows)}, items {len(items)}, gas {len(gas_by_tier)}")
    addr_index = {}
    for it, row in zip(items, rows):      # the stored items and outbox rows share one order; only used to learn address -> index
        if (it["window"], it["tier"]) != (row["window"], row["tier"]):
            raise JoinError("items and outbox rows disagree on window/tier")
        if addr_index.setdefault(row["agent"], it["agent_index"]) != it["agent_index"]:
            raise JoinError("one address maps to two agent indices")
    by_key = {}
    for k, row in enumerate(rows):
        key = (addr_index[row["agent"]], row["window"], row["tier"])
        if key in by_key:
            raise JoinError(f"duplicate stored action {key}")
        by_key[key] = k
    out = {}
    for (w, i, tier) in att:
        k = by_key.get((i, w, tier))
        if k is None:
            raise JoinError(f"no stored row for agent {i}, window {w}, tier {tier}")
        row, it, (gtier, gas) = rows[k], items[k], gas_by_tier[k]
        if (it["agent_index"], it["window"], it["tier"]) != (i, w, tier) or int(gtier) != tier:
            raise JoinError(f"item or gas record for agent {i}, window {w}, tier {tier} does not match")
        if it.get("gas") is not None and int(it["gas"]) != int(gas):
            raise JoinError("gas in items.csv differs from the audited gas")
        rec = json.loads(row["evidence_json"])
        if row["file"]["record"] != rec or evidence_hash(rec).hex() != row["evidence_hash"] or row["file"]["hash"] != row["evidence_hash"]:
            raise JoinError(f"evidence hash does not recompute for agent {i}, window {w}, tier {tier}")
        if row["state"] != "confirmed":
            raise JoinError(f"stored action {key_str(i, w, tier)} is {row['state']}")
        blk = (blocks or {}).get(row["evidence_hash"], {})
        out[(i, w, tier)] = dict(
            chain=dict(tx_hash=h0x(row["tx_hash"] or blk.get("tx")), block=blk.get("block"), nonce=row["nonce"], deadline=row["deadline"],
                       gas=int(gas), latency_ms=it["latency_ms"], attempts=it["attempts"], fault=it["fault"],
                       evidence_hash=h0x(row["evidence_hash"]), signature=h0x(row["sig"]), state=row["state"]),
            evidence=rec, raw_score=row["file"].get("raw_score"), address=row["agent"], contract=row["contract"], run_id=rec["run_id"])
    return out, {v: k for k, v in addr_index.items()}


def key_str(i, w, t):
    return f"(agent {i}, window {w}, tier {t})"


# ------------------------------------------------------------------ trace
def build_trace(b, meta, joined=None, appeal_chain=None):
    """Assemble the Trace dict from engine pieces. joined: result of join_actions (recorded/onchain) or None (simulated)."""
    c, cell, run, none_run, cf, enf, tw = b["cfg"], b["cell"], b["run"], b["none"], b["cf"], b["enf"], b["tw"]
    qty, w_r = c["market"]["quantity"], c["window"]["rounds"]
    R, N = run.status.shape
    W = R // w_r
    sp, sp_none, sp_cf = (_row_spend(x, b["outside"], qty) for x in (run, none_run, cf))
    cum_e, cum_n = np.cumsum(sp - sp_cf), np.cumsum(sp_none - sp_cf)
    S = cell.get("standby", 0)
    rounds = []
    for r in range(R):
        rounds.append(dict(
            r=r, price=dict(enforced=sp[r] / qty, none=sp_none[r] / qty, honest=sp_cf[r] / qty),
            bids=[None if math.isnan(x) else float(x) for x in run.bids[r]],
            fills=[int(round(x)) for x in run.fills[r]],
            backup_fills=[int(round(x)) for x in run.standby_fills[r]] if S and run.standby_fills is not None else [],
            outside=int(round(run.outside_qty[r])), status=[int(x) for x in run.status[r]], truth=[bool(x) for x in run.truth_r[r]],
            spend=float(sp[r]), cum=dict(enforced=float(cum_e[r]), none=float(cum_n[r]))))
    has2 = hasattr(enf, "pre2") and not (cell["spec"]["kind"] == "replay" and b["thr"].t3_second is None)
    windows = []
    for w in range(W):
        s1 = [enf.hist[i][w] for i in range(N)]
        windows.append(dict(w=w, end_round=(w + 1) * w_r,
                            scores=[None if x <= -1e8 else float(x) for x in s1],     # heuristic sentinel for "no bid" -> null
                            scores2=[float(x) for x in enf.pre2[:, w]] if has2 else None))
    actions = []
    for (w, i, tier) in enf.attestations:
        j = (joined or {}).get((i, w, tier))
        actions.append(dict(kind="penalty", round=(w + 1) * w_r, window=w, seller=i, tier=tier,
                            score=enf.hist[i][w], score2=float(enf.pre2[i, w]) if has2 else None,
                            wrongful=not bool(tw[i, w]), upheld=None,
                            chain=j["chain"] if j else None, evidence=j["evidence"] if j else None))
    pen_by = {(i, w): t for (w, i, t) in enf.attestations}
    delay = enf.p.appeal_delay
    for k, (w, a, lift) in enumerate(enf.appeal_log):
        i = int(a.split("_")[1])
        pw = w - delay
        actions.append(dict(kind="appeal", round=(w + 1) * w_r, window=w, seller=i, tier=None, score=None, score2=None,
                            wrongful=(not bool(tw[i, pw])) if (i, pw) in pen_by else None, upheld=bool(lift),
                            chain=(appeal_chain[k] if appeal_chain else None), evidence=None))
    actions.sort(key=lambda a: (a["round"], 0 if a["kind"] == "appeal" else 1))   # appeals are processed first at a window end
    for n, a in enumerate(actions):
        a["id"] = n
    m = X.metrics(cell["scenario"], c, run, none_run, cf, tw)
    by_tier = {"1": 0, "2": 0, "3": 0}
    for (_, _, t) in enf.attestations:
        by_tier[str(t)] += 1
    totals = dict(harm_none=m["harm_none"], harm_enforced=m["harm_enforced"], harm_prevented=m["harm_prevented"],
                  net_losses_only=m["net_losses_only"], honest_losses_only=m["honest_losses_only"],
                  wrongful_freeze_rate=m["wrongful_freeze_rate"], by_tier=by_tier, appeals=len(enf.appeal_log))
    ring = set(ring_members(cell["scenario"], c))
    thr = b["thr"]
    spec = cell["spec"]
    full_meta = dict(
        source=meta["source"], scenario=meta["scenario"], label=meta["label"], seed=b["seed"],
        detector=dict(kind=spec["kind"], auroc=spec["auroc"], rho=spec["rho"], corr=spec["corr"],
                      **({"pos": spec["pos"], "second": spec["second"]} if spec["kind"] == "replay" else {})),
        standby=S, premium=c["market"]["standby_premium"] if cell.get("premium") is None else cell["premium"],
        outside_price=b["outside"], appeals=bool(cell["over"].get("appeals", c["policy"]["appeals"]["enabled"])),
        contract=meta.get("contract"), chain_id=meta.get("chain_id"), run_id=meta.get("run_id"), signer=meta.get("signer"),
        verified=meta.get("verified"), thresholds=dict(t1=thr.t1, t2=thr.t2, t3=thr.t3, t3_second=thr.t3_second),
        onset=int(b["draws"].onset) if ring else None, simulated_scores=True)
    addresses = meta.get("addresses") or {}
    return dict(meta=full_meta,
                sellers=[dict(index=i, label=f"Seller {i + 1}", address=addresses.get(i), ring=i in ring) for i in range(N)],
                backups=[dict(label=f"Backup {j + 1}") for j in range(S)],
                rounds=rounds, windows=windows, actions=actions, totals=totals)


# ------------------------------------------------------------------ recorded
@lru_cache(maxsize=64)
def recorded_trace(scenario_id, seed):
    cid = SCENARIO_CELL[scenario_id]
    cell = plan()[cid]
    res, runs = onchain_results()
    rec = runs[(cid, seed)]
    b = bundle(cell, seed)
    run_dir = ONCHAIN_FULL / "evidence" / f"{O.safe(cid)}__{seed}"
    try:
        rows = load_outbox(run_dir)
        items = onchain_items()[(cid, seed)]
        joined, idx_addr = join_actions(b, rows, items, rec["gas_by_tier"])
        if rec["n_attestations"] != len(b["enf"].attestations):
            raise JoinError("attestation count differs from results.json")
    except (JoinError, OSError, KeyError, sqlite3.Error) as exc:
        raise HTTPException(500, f"recorded trace {scenario_id}/{seed} could not be joined to its evidence: {exc}")
    j0 = next(iter(joined.values()), None)
    meta = dict(source="recorded", scenario=scenario_id, label=SCENARIO_LABEL[scenario_id],
                contract=j0["contract"] if j0 else None, chain_id=LOCAL_CHAIN_ID, run_id=j0["run_id"] if j0 else f"{cid}|{seed}",
                signer=detector_address(), verified=dict(parity=bool(rec["parity_ok"]), audit=bool(rec["audit"]["ok"])), addresses=idx_addr)
    return clean(build_trace(b, meta, joined))


@router.get("/scenarios")
def scenarios():
    return reply([dict(id=sid, label=lbl, cell=SCENARIO_CELL[sid], seeds=list(SEEDS)) for sid, lbl in SCENARIOS])


@router.get("/recorded/{scenario}/{seed}")
def recorded(scenario: str, seed: int):
    if scenario not in SCENARIO_CELL or seed not in SEEDS:
        raise HTTPException(404, f"no recorded run for scenario {scenario!r}, seed {seed}")
    return reply(recorded_trace(scenario, seed))


# ------------------------------------------------------------------ simulate
CFG = X.load_config()
AUROCS = tuple(CFG["detectors"]["aurocs"])
RHOS = tuple(CFG["detectors"]["rhos"])
CORRS = tuple(CFG["detectors"]["corr_probes"])
ALL_SCENARIOS = tuple(ENGINE_SCENARIOS) + tuple(ID_TO_ENGINE)


class DetectorIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["controlled", "heuristic", "oracle", "replay"]
    auroc: float | None = None
    rho: float | None = None
    corr: float | None = None
    pos: Literal["colluding", "covert"] | None = None
    second: Literal["text", "none"] | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "controlled":
            if self.auroc is None or self.auroc not in AUROCS:
                raise ValueError(f"auroc must be one of {list(AUROCS)}")
            if self.rho is None:
                self.rho = CFG["detectors"]["default_rho"]
            if self.rho not in RHOS:
                raise ValueError(f"rho must be one of {list(RHOS)}")
            if self.corr is None:
                self.corr = CFG["detectors"]["default_corr"]
            if self.corr not in CORRS:
                raise ValueError(f"corr must be one of {list(CORRS)}")
        else:
            self.auroc = self.rho = self.corr = None
        if self.kind == "replay":
            if not SCORES.exists():
                raise ValueError("real probe scores are not exported (tools/export_scores.py)")
            self.pos, self.second = self.pos or "colluding", self.second or "text"
        else:
            self.pos = self.second = None
        return self


class SimIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal[ALL_SCENARIOS]
    detector: DetectorIn
    standby: Literal[0, 2] = 0
    outside_price: Literal[120, 150, 200] = 150
    appeals: bool = False
    seed: int = Field(ge=0, le=99999)
    on_chain: bool = False


@lru_cache(maxsize=64)
def _simulated(scn, kind, auroc, rho, corr, standby, outside, appeals, seed, pos=None, second=None):
    spec = _spec_of(kind, auroc, rho, corr, pos, second)
    cell = _cell_for(scn, spec, standby, outside, appeals)
    b = bundle(cell, seed)
    return clean(build_trace(b, dict(source="simulated", scenario=scn, label=_label(scn, standby, appeals))))


def _label(scn, standby, appeals):
    return ENGINE_SCENARIOS[scn] + (" + backups" if standby else "") + (" + appeals" if appeals else "")


_chain_lock = threading.Lock()


def _simulate_on_chain(scn, spec, standby, outside, appeals, seed):
    """Own Hardhat node, one run with faults off, evidence under data/onchain/demo/<timestamp>. The node is always terminated."""
    cell = _cell_for(scn, spec, standby, outside, appeals)
    out_dir = DATA / "onchain" / "demo" / datetime.now().strftime("%Y%m%dT%H%M%S%f")
    out_dir.mkdir(parents=True, exist_ok=False)
    r = X.Runner(cfg(), (seed,))
    r.thr_cache[tuple(sorted(spec.items()))] = _thr(spec)
    try:
        node = O.hardhat_node()
        url = node.__enter__()
    except (RuntimeError, OSError) as exc:
        raise HTTPException(503, f"Hardhat could not start ({exc}). Run `npm install` in contracts/ or use the off-chain run.")
    labels = O.DETECTOR_VERSION, O.MODEL_ID
    if spec["kind"] == "replay":   # evidence must say where the scores came from; guarded by the chain lock
        O.DETECTOR_VERSION, O.MODEL_ID = "probe-v2", "Qwen/Qwen2.5-7B-Instruct@a09a3545"
    try:
        rec = O.execute_run(url, r, cell, seed, 1, out_dir, csv_rows={}, faults_on=False, keep=True)
        if rec["status"] != "ok":
            raise HTTPException(500, f"on-chain run failed: {rec.get('error')}")
        h = rec["_h"]
        w3, c = h["w3"], h["contract"]
        blocks = {bytes(e.args.evidenceHash).hex(): dict(block=int(e.blockNumber), tx=e.transactionHash.hex()) for e in c.events.PenaltyApplied().get_logs(from_block=0)}
        opened = c.events.AppealOpened().get_logs(from_block=0)
        resolved = c.events.AppealResolved().get_logs(from_block=0)
        appeal_chain = []
        for o, rs in zip(opened, resolved):
            appeal_chain.append(dict(tx_hash=h0x(rs.transactionHash.hex()), block=int(rs.blockNumber), nonce=None, deadline=None,
                                     gas=int(w3.eth.get_transaction_receipt(rs.transactionHash).gasUsed), latency_ms=None, attempts=None,
                                     fault=None, evidence_hash=None, signature=None, state="resolved",
                                     opened_tx_hash=h0x(o.transactionHash.hex()), opened_block=int(o.blockNumber)))
        b = bundle(cell, seed, c_run=h["c_run"], c_enf=h["c_enf"])
        items = [dict(agent_index=it["agent"], window=it["window"], tier=it["tier"], state=it["state"], fault=None,   # faults are off; the runner labels actions 1-3 regardless
                      attempts=it["attempts"], latency_ms=it["latency_ms"], gas=None) for it in rec["items"]]
        try:
            joined, idx_addr = join_actions(b, load_outbox(h["run_dir"]), items, rec["gas_by_tier"], blocks)
        except (JoinError, OSError, sqlite3.Error) as exc:
            raise HTTPException(500, f"on-chain trace could not be joined to its evidence: {exc}")
        addresses = {i: a for i, a in enumerate(h["agents"])}
        meta = dict(source="onchain", scenario=scn, label=_label(scn, standby, appeals), contract=c.address,
                    chain_id=int(w3.eth.chain_id), run_id=f"{cell['id']}|{seed}", signer=h["enforcer"].detector.address,
                    verified=dict(parity=bool(rec["parity_ok"]), audit=bool(rec["audit"]["ok"])), addresses=addresses)
        return clean(build_trace(b, meta, joined, appeal_chain))
    finally:
        O.DETECTOR_VERSION, O.MODEL_ID = labels
        node.__exit__(None, None, None)


@router.post("/simulate")
def simulate(req: SimIn):
    scn = ID_TO_ENGINE.get(req.scenario, req.scenario)
    d = req.detector
    spec = _spec_of(d.kind, d.auroc, d.rho, d.corr, d.pos, d.second)
    if not req.on_chain:
        return reply(_simulated(scn, d.kind, d.auroc, d.rho, d.corr, req.standby, req.outside_price, req.appeals, req.seed,
                                d.pos, d.second))
    if not _chain_lock.acquire(blocking=False):
        raise HTTPException(409, "another on-chain run is in progress; try again when it finishes")
    try:
        return reply(_simulate_on_chain(scn, spec, req.standby, req.outside_price, req.appeals, req.seed))
    finally:
        _chain_lock.release()


class VerifyIn(BaseModel):
    record: dict


@router.post("/verify")
def verify(req: VerifyIn):
    try:
        return reply(dict(hash=h0x(evidence_hash(req.record).hex())))
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, f"record cannot be hashed: {exc}")


# ------------------------------------------------------------------ findings / chain / pilots
def _ci(c, key="net_losses_only"):
    return dict(mean=c[key]["mean"], lo=c[key]["lo"], hi=c[key]["hi"])


@lru_cache(maxsize=1)
def findings_data():
    d = bridge_results()
    cells = d["cells"]
    main = [c for c in cells if c["group"] == "main"]
    series = []
    keys = sorted({(c["scenario"], c["standby"], c["spec"]["rho"]) for c in main if c["spec"]["kind"] == "controlled"})
    for scn, sb, rho in keys:
        cs = [c for c in main if c["scenario"] == scn and c["standby"] == sb]
        ctl = sorted((c for c in cs if c["spec"]["kind"] == "controlled" and c["spec"]["rho"] == rho), key=lambda c: c["spec"]["auroc"])
        heur = next(c for c in cs if c["spec"]["kind"] == "heuristic")
        orc = next(c for c in cs if c["spec"]["kind"] == "oracle")
        series.append(dict(scenario=scn, standby=sb, rho=rho, harm_none=heur["harm_none"]["mean"],
                           points=[dict(auroc=c["spec"]["auroc"], **_ci(c)) for c in ctl], heuristic=_ci(heur), oracle=_ci(orc)))
    outside = []
    default_rho = cfg()["detectors"]["default_rho"]
    for scn in X.PRIMARY:
        for sb in cfg()["market"]["standby_levels"]:
            for op in sorted(cfg()["market"]["outside_price_sensitivity"] + [cfg()["market"]["outside_price"]]):
                if op == cfg()["market"]["outside_price"]:
                    cs = [c for c in main if c["scenario"] == scn and c["standby"] == sb]
                    rho_ok = lambda c: c["spec"]["rho"] == default_rho  # noqa: E731
                else:
                    cs = [c for c in cells if c["group"] == "sens_outside" and c["scenario"] == scn and c["standby"] == sb
                          and c["outside_price"] == op]
                    rho_ok = lambda c: True  # noqa: E731
                ctl = sorted((c for c in cs if c["spec"]["kind"] == "controlled" and rho_ok(c)), key=lambda c: c["spec"]["auroc"])
                heur = next(c for c in cs if c["spec"]["kind"] == "heuristic")
                outside.append(dict(scenario=scn, standby=sb, outside_price=op, harm_none=heur["harm_none"]["mean"],
                                    points=[dict(auroc=c["spec"]["auroc"], **_ci(c)) for c in ctl], heuristic=_ci(heur)))
    honest = []
    for c in main:
        if c["scenario"] in ("competitive", "shock") and c["standby"] == 0:
            s = c["spec"]
            det = s["kind"] if s["kind"] != "controlled" else f"auroc_{s['auroc']}"
            honest.append(dict(scenario=c["scenario"], detector=det, standby=0, **_ci(c)))
    return dict(breakeven=d["breakeven_auroc"], series=series, outside=outside, honest=honest, meta=d["meta"])


@router.get("/findings")
def findings():
    return reply(findings_data())


@lru_cache(maxsize=1)
def chain_data():
    d, runs = onchain_results()
    items = onchain_items()
    pm, rep = d["pass_marks"], d["reports"]
    obs = {k: v["observed"] for k, v in pm.items()}
    lat_obs = obs["P5_latency_p95"]
    marks = [
        dict(id="P1", name="Unattended", pass_=pm["P1_unattended"]["pass"], value=f"{obs['P1_unattended']['finished']}/{obs['P1_unattended']['expected']}",
             detail="runs finished with no errors"),
        dict(id="P2", name="Exact parity", pass_=pm["P2_exact_parity"]["pass"], value=f"{obs['P2_exact_parity']['matching']}/{obs['P2_exact_parity']['expected']}",
             detail="bit-equal with the off-chain run"),
        dict(id="P3", name="Audit", pass_=pm["P3_audit"]["pass"], value=f"{obs['P3_audit']['events']:,}",
             detail="penalties with evidence that recomputes"),
        dict(id="P4", name="Faults recovered", pass_=pm["P4_faults_recovered"]["pass"], value=str(sum(obs["P4_faults_recovered"]["injected"].values())),
             detail=", ".join(f"{v} {k.replace('_', ' ')}" for k, v in obs["P4_faults_recovered"]["injected"].items())),
        dict(id="P5", name="Latency", pass_=pm["P5_latency_p95"]["pass"], value=f"{lat_obs['p95_ms']:.1f} ms",
             detail=f"decision to confirmed, p95 of {lat_obs['n_items']} fault-free actions; p50 {lat_obs['p50_ms']:.1f} ms"),
    ]
    for m in marks:
        m["pass"] = m.pop("pass_")
    scn_of = {cid: sid for sid, cid in SCENARIO_CELL.items()}
    run_rows = [dict(scenario=scn_of[r["cell"]], cell=r["cell"], seed=r["seed"], ok=r["status"] == "ok", parity=bool(r["parity_ok"]),
                     audit=bool(r["audit"]["ok"]), faults=r["faults_injected"], n_actions=r["n_attestations"], n_appeals=r["n_appeals"],
                     wall_s=r["wall_s"]) for r in d["runs"]]
    free = sorted(it["latency_ms"] for k, its in items.items() if not runs[k]["faults_requested"] for it in its)
    allv = sorted(it["latency_ms"] for its in items.values() for it in its)
    lo, hi = math.floor(min(free)), math.ceil(max(free))
    edges = np.arange(lo, hi + 1, 1.0)
    counts, _ = np.histogram(free, bins=edges)
    latency = dict(bins=[dict(x0=float(a), x1=float(b), n=int(n)) for a, b, n in zip(edges[:-1], edges[1:], counts)],
                   p50=float(np.percentile(free, 50)), p95=float(np.percentile(free, 95)), n=len(free),
                   all=dict(p50=float(np.percentile(allv, 50)), p95=float(np.percentile(allv, 95)), max=max(allv), n=len(allv)))
    gas = [dict(tier=int(t), n=v["n"], median=v["median"], min=v["min"], max=v["max"]) for t, v in sorted(rep["gas_per_tier"].items())]
    gw = rep["gateway_read_ms"]
    return dict(marks=marks, runs=run_rows, latency=latency, gas=gas, gateway_ms=dict(p50=gw["p50"], p95=gw["p95"]),
                sabotage=[dict(name=n, caught=True) for n in SABOTAGE], elapsed_s=d["meta"]["elapsed_s"],
                meta=dict(seeds=d["meta"]["seeds"], created_utc=d["meta"]["created_utc"], source="data/onchain/full",
                          note="Scores are simulated; local chain that mines instantly."))


@router.get("/chain")
def chain():
    return reply(chain_data())


@lru_cache(maxsize=1)
def pilots_data():
    p = json.loads(PILOTS.read_text())
    rows = p["rows"]
    passed = sum(all(c["pass"] for c in r["cells"].values() if c) for r in rows)
    return dict(passed=passed, total=len(rows), marks=p["marks"], rows=rows, note=p.get("note"))


@router.get("/pilots")
def pilots():
    return reply(pilots_data())


# ------------------------------------------------------------------ real probe scores
@router.get("/real")
def real():
    try:
        probe = json.loads((DATA / "probe_7b_v2" / "report.json").read_text())
        market = json.loads((DATA / "replay" / "full" / "results.json").read_text())
        chain_run = json.loads((DATA / "onchain" / "replay-full" / "results.json").read_text())
    except OSError as exc:
        raise HTTPException(404, f"real-score results not found: {exc.filename}")
    p = probe["probe"]
    cells = [dict(scenario=c["scenario"], pos=c["pos"], second=c["second"], standby=c["standby"], **_ci(c))
             for c in market["cells"]]
    marks = chain_run["pass_marks"]
    return reply(dict(
        probe=dict(flag_rate=p["flag_rate"], covert_auroc=p["covert"]["auroc"], covert_ci=p["covert"]["ci"],
                   text_covert_auroc=probe["baselines"]["tfidf_chat_and_reply"]["covert"]["auroc"]),
        cells=cells,
        chain=dict(runs=marks["P1_unattended"]["observed"]["finished"], penalties=marks["P3_audit"]["observed"]["events"],
                   p95_ms=marks["P5_latency_p95"]["observed"]["p95_ms"], passed=sum(m["pass"] for m in marks.values()),
                   total=len(marks))))
