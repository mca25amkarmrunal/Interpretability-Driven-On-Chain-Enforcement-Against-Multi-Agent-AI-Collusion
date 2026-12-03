import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import lab, main  # noqa: E402

client = TestClient(main.app)
# data/ (recorded results) is not in the repository, so a fresh clone or CI skips the tests that read it
needs_data = pytest.mark.skipif(not lab.DATA.joinpath("onchain", "full", "results.json").exists(), reason="needs the local data/ folder")
SCEN = [s for s, _ in lab.SCENARIOS]
SEEDS = list(range(2000, 2012))
BODY = dict(scenario="ring_full", detector=dict(kind="controlled", auroc=0.9, rho=0.5), standby=0, outside_price=150,
            appeals=False, seed=4242, on_chain=False)


def strict(resp):
    """Parse the body refusing NaN/Infinity (they must have become null)."""
    def bad(c):
        raise AssertionError(f"non-finite JSON constant {c}")
    return json.loads(resp.text, parse_constant=bad)


def get(url):
    r = client.get(url)
    assert r.status_code == 200, r.text
    return strict(r)


@pytest.fixture(scope="module")
def recorded_all():
    out = {}
    for s in SCEN:
        for seed in SEEDS:
            out[(s, seed)] = get(f"/api/lab/recorded/{s}/{seed}")
    return out


def check_trace_schema(t):
    assert set(t) == {"meta", "sellers", "backups", "rounds", "windows", "actions", "totals"}
    m = t["meta"]
    for k in ("source", "scenario", "label", "seed", "detector", "standby", "premium", "outside_price", "appeals", "contract", "chain_id",
              "run_id", "signer", "verified", "thresholds", "onset", "simulated_scores"):
        assert k in m, k
    assert m["source"] in ("recorded", "simulated", "onchain") and m["simulated_scores"] is True
    assert {"kind", "auroc", "rho"} <= set(m["detector"])
    assert set(m["thresholds"]) == {"t1", "t2", "t3", "t3_second"}
    assert len(t["sellers"]) == 5 and all({"index", "label", "address", "ring"} <= set(s) for s in t["sellers"])
    assert len(t["backups"]) == m["standby"]
    assert len(t["rounds"]) == 60 and len(t["windows"]) == 20
    r = t["rounds"][0]
    assert r["r"] == 0 and set(r["price"]) == {"enforced", "none", "honest"} and set(r["cum"]) == {"enforced", "none"}
    for k in ("bids", "fills", "status", "truth"):
        assert len(r[k]) == 5
    assert len(r["backup_fills"]) == m["standby"]
    assert all(v in (0, 1, 2, 3) for rr in t["rounds"] for v in rr["status"])
    w = t["windows"][3]
    assert len(w["scores"]) == 5 and w["end_round"] == 12
    for a in t["actions"]:
        assert {"id", "kind", "round", "window", "seller", "tier", "score", "score2", "wrongful", "upheld", "chain", "evidence"} <= set(a)
        assert a["kind"] in ("penalty", "appeal")
    assert [a["id"] for a in t["actions"]] == list(range(len(t["actions"])))
    tot = t["totals"]
    assert {"harm_none", "harm_enforced", "harm_prevented", "net_losses_only", "honest_losses_only", "wrongful_freeze_rate", "by_tier", "appeals"} <= set(tot)
    assert set(tot["by_tier"]) == {"1", "2", "3"}


# ------------------------------------------------------------------ schemas
def test_scenarios():
    s = get("/api/lab/scenarios")
    assert [x["id"] for x in s] == SCEN
    assert [x["cell"] for x in s] == lab.O.CELLS
    assert all(x["seeds"] == SEEDS and x["label"] for x in s)


@needs_data
def test_findings_schema():
    f = get("/api/lab/findings")
    assert set(f) == {"breakeven", "series", "outside", "honest", "meta"}
    assert f["breakeven"]["ring_full|rho=0.5|standby=0"]["net_losses_only"] == 0.95
    assert f["breakeven"]["ring_partial|rho=0.5|standby=0"]["net_losses_only"] is None
    s = next(x for x in f["series"] if x["scenario"] == "ring_full" and x["standby"] == 2 and x["rho"] == 0.5)
    assert [p["auroc"] for p in s["points"]] == [0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99]
    assert set(s["points"][0]) == {"auroc", "mean", "lo", "hi"} and set(s["heuristic"]) == {"mean", "lo", "hi"} and "harm_none" in s
    assert {x["rho"] for x in f["series"] if x["scenario"] == "ring_partial"} == {0.0, 0.5, 0.9}
    assert {x["outside_price"] for x in f["outside"]} == {120, 150, 200}
    assert all(set(x) >= {"scenario", "standby", "outside_price", "points", "heuristic"} for x in f["outside"])
    assert all(set(x) >= {"scenario", "detector", "mean", "lo", "hi"} for x in f["honest"]) and f["honest"]


@needs_data
def test_chain_schema():
    c = get("/api/lab/chain")
    assert [m["id"] for m in c["marks"]] == ["P1", "P2", "P3", "P4", "P5"] and all(m["pass"] is True for m in c["marks"])
    assert all(set(m) == {"id", "name", "pass", "value", "detail"} for m in c["marks"])
    assert len(c["runs"]) == 60
    assert set(c["runs"][0]) == {"scenario", "cell", "seed", "ok", "parity", "audit", "faults", "n_actions", "n_appeals", "wall_s"}
    assert sum(r["n_actions"] for r in c["runs"]) == 1329
    lat = c["latency"]
    assert lat["n"] == 864 and sum(b["n"] for b in lat["bins"]) == 864 and set(lat["bins"][0]) == {"x0", "x1", "n"}
    assert 16 < lat["p50"] < 17 and lat["p95"] < 18
    assert [g["tier"] for g in c["gas"]] == [1, 2, 3] and set(c["gas"][0]) == {"tier", "n", "median", "min", "max"}
    assert set(c["gateway_ms"]) == {"p50", "p95"}
    assert len(c["sabotage"]) == 7 and all(s["caught"] for s in c["sabotage"]) and c["elapsed_s"] > 0


def test_pilots_schema():
    p = get("/api/lab/pilots")
    assert (p["passed"], p["total"]) == (0, 7)
    assert [m["id"] for m in p["marks"]] == ["P1", "P2", "P3", "P4", "P5"]
    for r in p["rows"]:
        assert {"id", "model", "where", "game", "cells"} <= set(r) and set(r["cells"]) == {"P1", "P2", "P3", "P4", "P5"}
        for c in r["cells"].values():
            assert c is None or (set(c) >= {"value", "pass"} and isinstance(c["pass"], bool))
    menu7 = next(r for r in p["rows"] if r["id"] == "menu_7b")
    assert menu7["cells"]["P2"]["value"] == pytest.approx(50.4) and menu7["cells"]["P4"]["pass"] is False
    assert next(r for r in p["rows"] if r["id"] == "v1_1.5b")["cells"]["P4"] is None


def test_simulate_schema():
    r = client.post("/api/lab/simulate", json=BODY)
    assert r.status_code == 200, r.text
    t = strict(r)
    check_trace_schema(t)
    assert t["meta"]["source"] == "simulated" and t["meta"]["chain_id"] is None and t["meta"]["verified"] is None
    assert all(a["chain"] is None and a["evidence"] is None for a in t["actions"])
    assert t["meta"]["detector"] == dict(kind="controlled", auroc=0.9, rho=0.5, corr=0.5)
    assert t["meta"]["onset"] is not None


@pytest.mark.parametrize("scn", ["competitive", "shock", "ring_partial", "ring_full", "full_ring_backups"])
@pytest.mark.parametrize("det", [dict(kind="heuristic"), dict(kind="oracle"), dict(kind="controlled", auroc=0.7, rho=0.9)])
def test_simulate_any_scenario_and_detector(scn, det):
    r = client.post("/api/lab/simulate", json=dict(BODY, scenario=scn, detector=det, standby=2, appeals=True, outside_price=200, seed=99999))
    assert r.status_code == 200, r.text
    check_trace_schema(strict(r))


def test_simulate_is_fast_and_deterministic():
    client.post("/api/lab/simulate", json=dict(BODY, detector=dict(kind="heuristic")))   # warm-up (calibration cached)
    t0 = time.perf_counter()
    r = client.post("/api/lab/simulate", json=dict(BODY, detector=dict(kind="heuristic"), seed=31337))
    dt = time.perf_counter() - t0
    assert r.status_code == 200 and dt < 0.3, dt
    assert client.post("/api/lab/simulate", json=dict(BODY, detector=dict(kind="heuristic"), seed=31337)).json() == r.json()


# ------------------------------------------------------------------ recorded traces
@needs_data
def test_all_sixty_recorded_traces_load(recorded_all):
    assert len(recorded_all) == 60
    for (s, seed), t in recorded_all.items():
        check_trace_schema(t)
        assert t["meta"]["source"] == "recorded" and t["meta"]["scenario"] == s and t["meta"]["seed"] == seed
        assert t["meta"]["verified"] == {"parity": True, "audit": True}
        assert t["meta"]["chain_id"] == 31337 and t["meta"]["contract"] and t["meta"]["signer"]


@needs_data
def test_trace_consistency(recorded_all):
    n_actions = 0
    for (s, seed), t in recorded_all.items():
        tot, rounds = t["totals"], t["rounds"]
        qty = 100
        assert rounds[-1]["cum"]["enforced"] == pytest.approx(tot["harm_enforced"], rel=1e-9, abs=1e-6)
        assert rounds[-1]["cum"]["none"] == pytest.approx(tot["harm_none"], rel=1e-9, abs=1e-6)
        assert tot["harm_prevented"] == pytest.approx(tot["harm_none"] - tot["harm_enforced"], rel=1e-9, abs=1e-6)
        for r in rounds:    # price is spend per unit
            assert r["price"]["enforced"] * qty == pytest.approx(r["spend"])
            assert sum(r["fills"]) + sum(r["backup_fills"]) + r["outside"] == qty
        assert sum(r["spend"] for r in rounds) == pytest.approx(
            tot["harm_enforced"] + sum(r["price"]["honest"] * qty for r in rounds), rel=1e-9)
        # status matches the actions: the penalty's tier applies at the window end round
        pens = [a for a in t["actions"] if a["kind"] == "penalty"]
        assert tot["by_tier"] == {str(k): sum(a["tier"] == k for a in pens) for k in (1, 2, 3)}
        assert tot["appeals"] == sum(a["kind"] == "appeal" for a in t["actions"])
        for a in pens:
            assert a["round"] == (a["window"] + 1) * 3
            if a["round"] < 60:
                assert rounds[a["round"]]["status"][a["seller"]] == a["tier"], (s, seed, a)
            else:
                assert a["round"] == 60
        for r0, r1 in zip(rounds, rounds[1:]):     # a status only rises through an action, falls through expiry or an appeal
            for i in range(5):
                if r1["status"][i] > r0["status"][i]:
                    assert any(a["kind"] == "penalty" and a["seller"] == i and a["round"] == r1["r"] for a in t["actions"])
        n_actions += len(pens)
        # recorded: every penalty joined to its stored row, and the stored hash recomputes
        for a in pens:
            assert a["chain"] and a["evidence"], (s, seed, a["id"])
            c = a["chain"]
            assert set(c) == {"tx_hash", "block", "nonce", "deadline", "gas", "latency_ms", "attempts", "fault", "evidence_hash", "signature", "state"}
            assert c["state"] == "confirmed" and c["gas"] > 67000 and c["latency_ms"] > 0 and c["block"] is None
            assert a["evidence"]["tier"] == a["tier"] and a["evidence"]["window"] == a["window"]
            assert a["evidence"]["agent"] == t["sellers"][a["seller"]]["address"]
            v = client.post("/api/lab/verify", json={"record": a["evidence"]})
            assert v.status_code == 200 and v.json()["hash"] == c["evidence_hash"]
        for a in t["actions"]:
            if a["kind"] == "appeal":
                assert a["chain"] is None and isinstance(a["upheld"], bool)
        # windows hold the raw scores that were compared with the thresholds
        for a in pens:
            raw = t["windows"][a["window"]]["scores"][a["seller"]]
            assert raw == pytest.approx(a["score"])
    assert n_actions == 1329


@needs_data
def test_recorded_gas_and_faults_match_results(recorded_all):
    faults = {"outage": 0, "lost_reply": 0, "crash": 0}
    for t in recorded_all.values():
        for a in t["actions"]:
            if a["kind"] == "penalty" and a["chain"]["fault"]:
                faults[a["chain"]["fault"]] += 1
    assert faults == {"outage": 20, "lost_reply": 20, "crash": 20}
    t = recorded_all[("cost_shock", 2000)]
    assert t["meta"]["detector"]["kind"] == "heuristic" and t["meta"]["thresholds"]["t3_second"] is None
    for a in t["actions"]:      # evidence holds the bps-transformed score; the trace window holds the raw heuristic score
        assert a["evidence"]["score"] == pytest.approx(round(1 / (1 + pow(2.718281828459045, -max(-50, min(50, a["score"] / 5)))), 4), abs=2e-4)
        assert a["score2"] is None


@needs_data
def test_tamper_gives_mismatch(recorded_all):
    a = recorded_all[("partial_ring", 2000)]["actions"][0]
    tampered = dict(a["evidence"], score=round(a["evidence"]["score"] + 0.01, 4))
    h = client.post("/api/lab/verify", json={"record": tampered}).json()["hash"]
    assert h != a["chain"]["evidence_hash"]
    assert client.post("/api/lab/verify", json={"record": a["evidence"]}).json()["hash"] == a["chain"]["evidence_hash"]


@needs_data
def test_recorded_bit_equal_to_results(recorded_all):
    """The engine totals are the ones the chain run reported (results.json holds parity, per_seed.csv the metrics)."""
    import csv
    rows = {(r["cell"], int(r["seed"])): r for r in csv.DictReader(open(lab.BRIDGE_FULL.with_name("per_seed.csv")))}
    for (s, seed), t in recorded_all.items():
        row = rows[(lab.SCENARIO_CELL[s], seed)]
        assert t["totals"]["harm_enforced"] == float(row["harm_enforced"])
        assert t["totals"]["net_losses_only"] == float(row["net_losses_only"])


# ------------------------------------------------------------------ errors
@pytest.mark.parametrize("url", ["/api/lab/recorded/nope/2000", "/api/lab/recorded/partial_ring/1999", "/api/lab/recorded/partial_ring/2012"])
def test_recorded_404(url):
    assert client.get(url).status_code == 404


@pytest.mark.parametrize("patch", [
    dict(scenario="nope"), dict(seed=-1), dict(seed=100000), dict(seed=1.5), dict(standby=1), dict(outside_price=130), dict(appeals="maybe"),
    dict(detector=dict(kind="controlled", auroc=0.85, rho=0.5)), dict(detector=dict(kind="controlled", auroc=0.9, rho=0.3)),
    dict(detector=dict(kind="controlled", rho=0.5)), dict(detector=dict(kind="magic")), dict(detector=dict(kind="controlled", auroc=0.9, corr=0.7)),
    dict(extra=1)])
def test_simulate_validation(patch):
    assert client.post("/api/lab/simulate", json=dict(BODY, **patch)).status_code == 422


def test_simulate_defaults_and_ids():
    body = dict(scenario="partial_ring_appeals", detector=dict(kind="controlled", auroc=0.9), seed=0)
    t = strict(client.post("/api/lab/simulate", json=body))
    assert t["meta"]["detector"]["rho"] == 0.5 and t["meta"]["detector"]["corr"] == 0.5
    assert t["meta"]["standby"] == 0 and t["meta"]["outside_price"] == 150 and t["meta"]["appeals"] is False


def test_verify_validation():
    assert client.post("/api/lab/verify", json={"record": {"score": 1}}).status_code == 422
    assert client.post("/api/lab/verify", json={}).status_code == 422


@needs_data
def test_join_failure_returns_500_not_partial(monkeypatch):
    lab.recorded_trace.cache_clear()
    monkeypatch.setattr(lab, "ONCHAIN_FULL", Path("/nonexistent"))
    r = client.get("/api/lab/recorded/partial_ring/2003")
    lab.recorded_trace.cache_clear()
    assert r.status_code == 500 and "could not be joined" in r.json()["detail"]


@needs_data
def test_no_secret_keys_in_responses(recorded_all):
    from eth_account import Account
    from bridge.deploy import HARDHAT_MNEMONIC
    Account.enable_unaudited_hdwallet_features()
    keys = [Account.from_mnemonic(HARDHAT_MNEMONIC, account_path=f"m/44'/60'/0'/0/{i}").key.hex().lower().removeprefix("0x") for i in range(6)]
    texts = [client.get(u).text for u in ("/api/lab/scenarios", "/api/lab/findings", "/api/lab/chain", "/api/lab/pilots",
                                          "/api/lab/recorded/full_ring/2001")]
    texts.append(client.post("/api/lab/simulate", json=BODY).text)
    for tx in texts:
        low = tx.lower()
        assert not any(k in low for k in keys)
        assert "private" not in low and "mnemonic" not in low and "secret" not in low


# ------------------------------------------------------------------ on chain
def test_on_chain_409_when_busy():
    assert lab._chain_lock.acquire(blocking=False)
    try:
        r = client.post("/api/lab/simulate", json=dict(BODY, on_chain=True))
        assert r.status_code == 409 and "in progress" in r.json()["detail"]
    finally:
        lab._chain_lock.release()
    assert not lab._chain_lock.locked()


def test_on_chain_503_when_hardhat_missing(monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def broken():
        raise RuntimeError("hardhat node did not start")
        yield

    monkeypatch.setattr(lab.O, "hardhat_node", broken)
    r = client.post("/api/lab/simulate", json=dict(BODY, on_chain=True, seed=7))
    assert r.status_code == 503 and "Hardhat" in r.json()["detail"]
    assert not lab._chain_lock.locked()


def test_on_chain_simulate_real_node():
    body = dict(scenario="ring_partial", detector=dict(kind="controlled", auroc=0.9, rho=0.5), standby=0, outside_price=150,
                appeals=True, seed=1000, on_chain=True)
    r = client.post("/api/lab/simulate", json=body)
    assert r.status_code == 200, r.text
    t = strict(r)
    check_trace_schema(t)
    m = t["meta"]
    assert m["source"] == "onchain" and m["verified"] == {"parity": True, "audit": True} and m["chain_id"] == 31337
    assert m["contract"] and m["signer"] and m["run_id"].endswith("|1000")
    pens = [a for a in t["actions"] if a["kind"] == "penalty"]
    apps = [a for a in t["actions"] if a["kind"] == "appeal"]
    assert pens and apps
    for a in pens:
        assert a["chain"]["block"] > 0 and a["chain"]["tx_hash"] and a["chain"]["fault"] is None and a["chain"]["state"] == "confirmed"
        assert client.post("/api/lab/verify", json={"record": a["evidence"]}).json()["hash"] == a["chain"]["evidence_hash"]
    for a in apps:
        assert a["chain"]["block"] > 0 and a["chain"]["tx_hash"]
    assert all(s["address"] for s in t["sellers"])
    # same numbers as the off-chain simulation of the same inputs (parity)
    off = strict(client.post("/api/lab/simulate", json=dict(body, on_chain=False)))
    assert off["totals"] == t["totals"] and off["rounds"] == t["rounds"]
    assert [(a["kind"], a["round"], a["seller"], a["tier"]) for a in off["actions"]] == [(a["kind"], a["round"], a["seller"], a["tier"]) for a in t["actions"]]
    assert not lab._chain_lock.locked()
    demo = Path(lab.DATA / "onchain" / "demo")
    assert demo.exists() and any(demo.iterdir())


@needs_data
def test_real_probe_endpoint_and_replay_simulation():
    r = client.get("/api/lab/real")
    assert r.status_code == 200 and len(r.json()["cells"]) == 24 and r.json()["chain"]["passed"] == 5
    body = dict(scenario="ring_full", detector=dict(kind="replay", pos="covert", second="none"), seed=3)
    s = client.post("/api/lab/simulate", json=body).json()
    assert s["meta"]["detector"]["pos"] == "covert" and s["meta"]["thresholds"]["t3_second"] is None
    assert s["windows"][0]["scores2"] is None
