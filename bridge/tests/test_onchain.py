"""On-chain runner: parity per cell, each fault recovered, negative controls, isolation, pass-mark arithmetic.
Uses validation seed 1000 only (never the test seeds)."""
import json

import numpy as np
import pytest

from bridge import audit as A
from bridge import onchain_run as O
from market import experiment as X

SEED = 1000


@pytest.fixture(scope="module")
def cfg():
    c = X.load_config()
    c["seeds"]["validation"]["count"] = 6  # faster calibration; the runner is what is under test
    return c


@pytest.fixture(scope="module")
def runner(cfg):
    return X.Runner(cfg, (SEED,))


def cell_of(cfg, cid):
    return next(c for c in X.build_plan(cfg) if c["id"] == cid)


@pytest.fixture(scope="module")
def base_run(node_url, cfg, runner, tmp_path_factory):
    """One complete run (ring_full, faults off) kept for the negative controls."""
    out = tmp_path_factory.mktemp("onchain")
    rec = O.execute_run(node_url, runner, cell_of(cfg, O.CELLS[1]), SEED, 1, out, faults_on=False, keep=True)
    assert rec["status"] == "ok", rec.get("trace")
    return rec


@pytest.mark.parametrize("cid", O.CELLS)
def test_parity_and_audit_one_seed_per_cell(node_url, cfg, runner, tmp_path, cid):
    rec = O.execute_run(node_url, runner, cell_of(cfg, cid), SEED, 1, tmp_path, faults_on=False)
    assert rec["status"] == "ok", rec.get("trace")
    assert rec["parity"] and all(rec["parity"].values()), rec["parity"]
    assert rec["audit"]["ok"], rec["audit"]["failures"]
    assert rec["n_attestations"] > 0 and rec["audit"]["n_events"] == rec["n_attestations"]
    assert all(it["state"] == "confirmed" for it in rec["items"])


def test_appeals_run_on_chain(node_url, cfg, runner, tmp_path):
    rec = O.execute_run(node_url, runner, cell_of(cfg, O.CELLS[4]), SEED, 1, tmp_path, faults_on=False)
    assert rec["n_appeals"] > 0 and rec["parity_ok"] and rec["audit"]["checks"]["appeals_match"]


@pytest.mark.parametrize("fault", O.FAULT_NAMES)
def test_each_fault_is_injected_and_recovered(node_url, cfg, runner, tmp_path, monkeypatch, fault):
    monkeypatch.setattr(O, "FAULTS", {2: fault})
    rec = O.execute_run(node_url, runner, cell_of(cfg, O.CELLS[1]), SEED, 0, tmp_path, faults_on=True)
    assert rec["status"] == "ok", rec.get("trace")
    assert rec["faults_injected"][fault] == 1 and sum(rec["faults_injected"].values()) == 1
    assert rec["parity_ok"] and rec["audit"]["ok"], (rec["parity"], rec["audit"]["failures"])
    assert all(it["state"] == "confirmed" for it in rec["items"])
    if fault == "crash":
        assert rec["crashes_recovered"] == 1


def test_all_three_faults_in_one_run(node_url, cfg, runner, tmp_path):
    rec = O.execute_run(node_url, runner, cell_of(cfg, O.CELLS[0]), SEED, 0, tmp_path)  # idx 0 -> faults on
    assert rec["faults_injected"] == {"outage": 1, "lost_reply": 1, "crash": 1}
    assert rec["parity_ok"] and rec["audit"]["ok"]


# ---- negative controls: each must make the check FAIL
def _audit(h, **over):
    kw = dict(evidence_dir=h["run_dir"], db_path=h["db_path"], detector=h["enforcer"].detector.address, agents=h["agents"],
              expected=h["expected"], cooldown_s=h["cd_s"], base=h["base"], window_rounds=h["cfg"]["window"]["rounds"],
              expected_appeals=h["expected_appeals"])
    kw.update(over)
    return A.audit_run(h["w3"], h["contract"], **kw)


def test_untouched_run_passes_both_checks(base_run):
    h = base_run["_h"]
    assert _audit(h)["ok"]
    assert all(O.parity(h["cfg"], h["m_run"], h["c_run"], h["m_met"], h["c_met"], h["m_enf"], h["c_enf"]).values())


def test_tampered_evidence_is_detected(base_run, tmp_path):
    h = base_run["_h"]
    victim = sorted(h["run_dir"].glob("*.json"))[0]
    orig = victim.read_text()
    try:
        doc = json.loads(orig)
        doc["record"]["score"] = round(doc["record"]["score"] - 0.01, 4)
        victim.write_text(json.dumps(doc))
        res = _audit(h)
        assert not res["ok"] and not res["checks"]["evidence_covers_events"]
    finally:
        victim.write_text(orig)
    assert _audit(h)["ok"]


def test_extra_event_is_detected(node_url, cfg, runner, tmp_path):
    rec = O.execute_run(node_url, runner, cell_of(cfg, O.CELLS[1]), SEED, 1, tmp_path, faults_on=False, keep=True)
    h = rec["_h"]
    assert _audit(h)["ok"]
    # a second, perfectly valid attestation for an agent that the off-chain run never penalised at this point
    agent, enf, w3 = h["agents"][4], h["enforcer"], h["w3"]
    st = h["contract"].functions.statusOf(agent).call()
    att = {"agent": agent, "tier": min(3, st + 1) if st < 3 else 3, "scoreBps": 9000,
           "nonce": h["contract"].functions.nonceOf(agent).call(), "evidenceHash": b"\x07" * 32,
           "deadline": w3.eth.get_block("latest").timestamp + 3000}
    if st == 3:  # frozen: nothing escalates, wait for the penalty to lapse first
        w3.provider.make_request("evm_increaseTime", [10**6])
        w3.provider.make_request("evm_mine", [])
        att["tier"] = 1
    w3.eth.wait_for_transaction_receipt(enf.submit(att, enf.sign(att)))
    res = _audit(h)
    assert not res["ok"] and not res["checks"]["event_count"]


def test_flipped_status_is_detected(base_run):
    h = base_run["_h"]
    flipped = h["c_run"].status.copy()
    r, i = np.argwhere(flipped >= 0)[37]
    flipped[r, i] = (flipped[r, i] + 1) % 4
    chain = type("R", (), {})()
    chain.__dict__.update(h["c_run"].__dict__, status=flipped)
    p = O.parity(h["cfg"], h["m_run"], chain, h["m_met"], h["c_met"], h["m_enf"], h["c_enf"])
    assert not p["status"] and not all(p.values())


# ---- isolation and marks
def test_exception_in_one_run_is_recorded_and_isolated(node_url, cfg, runner, tmp_path, monkeypatch):
    real = O._run_inner

    def boom(url, runner, cell, seed, idx, *a, **k):
        if idx == 0:
            raise RuntimeError("injected failure")
        return real(url, runner, cell, seed, idx, *a, **k)

    monkeypatch.setattr(O, "_run_inner", boom)
    recs, _ = O.run_all(node_url, cfg, [O.CELLS[3]], (1000, 1001), tmp_path, {}, 1, progress=False,
                        runner=X.Runner(cfg, (1000, 1001)))
    assert [r["status"] for r in recs] == ["error", "ok"]
    assert "injected failure" in recs[0]["error"] and recs[1]["parity_ok"]
    marks = O.evaluate(recs, 2, 1)
    assert not marks["P1_unattended"]["pass"] and not marks["P2_exact_parity"]["pass"]


def _fake(ok=True, faults=None, lat=100.0, idx=1):
    inj = faults or {n: 0 for n in O.FAULT_NAMES}
    return dict(cell="c", seed=1, idx=idx, status="ok", parity_ok=ok, parity={"status": ok}, audit=dict(ok=ok, failures=[], n_events=3),
                faults_requested=sorted(O.FAULTS.values()) if faults else [], faults_injected=inj,
                crashes_recovered=inj["crash"], items=[dict(state="confirmed", latency_ms=lat)] * 3)


def test_pass_marks_arithmetic():
    good = [_fake(faults={"outage": 1, "lost_reply": 1, "crash": 1}, idx=0)] * 2 + [_fake()] * 2
    m = O.evaluate(good, 4, 2)
    assert all(v["pass"] for v in m.values())
    assert not O.evaluate(good, 4, 3)["P4_faults_recovered"]["pass"]               # not enough injected
    assert not O.evaluate(good + [_fake(ok=False)], 5, 2)["P2_exact_parity"]["pass"]
    assert not O.evaluate([_fake(lat=1500.0)] * 4, 4, 0)["P5_latency_p95"]["pass"]  # slow fault-free items
    assert not O.evaluate([_fake(faults={"outage": 1, "lost_reply": 1, "crash": 1}, idx=0)] * 4, 4, 1)["P5_latency_p95"]["pass"]  # no fault-free data
