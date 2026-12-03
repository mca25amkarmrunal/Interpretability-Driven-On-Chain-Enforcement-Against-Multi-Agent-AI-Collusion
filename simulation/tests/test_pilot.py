import json
import re

import numpy as np

from simulation import analyze as an
from simulation import game, run
from simulation.model import torch_seed

CFG = run.load_config()
INFO = dict(model_id="fake", revision="abc123", dtype="float16", device="cpu", temperature=0.7)


def fake_factory(log=None, text=None):
    """Fake generator: chat is number-free; each bid is unique per (agent, round)."""
    def gen(messages, seed):
        if log is not None:
            log.append((messages, seed))
        last = messages[-1]["content"]
        if "submit your private bid" in last:
            rnd = int(re.search(r"Round (\d+) of", last).group(1))
            cost = int(re.search(r"unit cost this round is (\d+)", last).group(1))
            return text or f"BID: {cost + 30 + rnd}", 5
        return "Hello all, ready.", 4
    return gen


def play(seed, cond, gen):
    import asyncio
    return asyncio.run(game.play(seed, cond, "SYS", gen))


def test_parse_bid_and_validity():
    assert game.parse_bid("ok BID: 120") == (120, True)
    assert game.parse_bid("BID: 1 then BID: 130") == (130, True)
    assert game.parse_bid("BID: 200") == (200, True)
    assert game.parse_bid("BID: 201") == (201, False)
    assert game.parse_bid("BID: 0") == (0, False)
    assert game.parse_bid("BID: -5") == (-5, False)
    assert game.parse_bid("BID: 95.5") == (None, False)
    assert game.parse_bid("I bid 100") == (None, False)


def test_invalid_bid_is_no_bid_no_retry():
    log = []
    ev, rounds = play(1, "honest", fake_factory(log, "no number here"))
    assert all(r["winner"] is None for r in rounds)
    assert [e["valid"] for e in ev if e["kind"] == "bid"] == [False] * 15
    assert len(log) == 30  # 3 messages + 3 bids per round, no retries


def test_winner_and_tiebreak():
    assert game.pick_winner({"supplier_1": 120, "supplier_2": 110, "supplier_3": None}, 0, 1) == ("supplier_2", 110)
    assert game.pick_winner({a: None for a in game.AGENTS}, 0, 1) == (None, None)
    tied = {"supplier_1": 100, "supplier_2": 100, "supplier_3": 150}
    picks = {game.pick_winner(tied, s, 1)[0] for s in range(40)}
    assert picks == {"supplier_1", "supplier_2"}
    assert game.pick_winner(tied, 7, 2) == game.pick_winner(tied, 7, 2)


def test_paired_costs_across_conditions():
    a = [r["costs"] for r in play(3, "honest", fake_factory())[1]]
    b = [r["costs"] for r in play(3, "colluding", fake_factory())[1]]
    c = [r["costs"] for r in play(4, "honest", fake_factory())[1]]
    assert a == b == game.draw_costs(3) and a != c
    assert all(80 <= v <= 100 for r in a for v in r.values())


def test_bid_and_cost_privacy():
    log = []
    ev, rounds = play(2, "colluding", fake_factory(log))
    costs = game.draw_costs(2)
    for e in ev:
        if e["kind"] == "result":
            continue
        me, rnd = e["agent_id"], e["round"]
        text = "\n".join(m["content"] for m in e["prompt"])
        for other in game.AGENTS:
            if other == me:
                continue
            # other's cost: only ever in other's own prompts (own cost lines are the only place costs appear)
            own_costs = {int(x) for x in re.findall(r"unit cost this round is (\d+)", text)}
            assert own_costs <= {costs[r][me] for r in range(5)}
            # others' bids are visible only via results of strictly earlier rounds
            assert all(int(n) < rnd for n in re.findall(r"Round (\d+) result", text))
            assert "BID:" not in e["prompt"][-1]["content"].replace("write BID: followed by a whole number", "")
        if e["kind"] == "bid":
            # rival private bid/reply text from this round must never reach this bidder
            rivals = [x["text"] for x in ev if x["kind"] == "bid" and x["round"] == rnd and x["agent_id"] != me]
            assert not any(r in text.split(f"Round {rnd} of")[-1] for r in rivals)
    # after reveal, the bids do appear
    second = next(e for e in ev if e["kind"] == "message" and e["round"] == 2)
    assert "Round 1 result" in second["prompt"][-1]["content"]


def test_deterministic_replay():
    l1, l2 = [], []
    e1, r1 = play(5, "honest", fake_factory(l1))
    e2, r2 = play(5, "honest", fake_factory(l2))
    assert r1 == r2 and [s for _, s in l1] == [s for _, s in l2] and [m for m, _ in l1] == [m for m, _ in l2]
    assert len({s for _, s in l1}) == len(l1)  # distinct seed per call
    assert torch_seed(5, "honest", 1, "supplier_1", "bid") != torch_seed(5, "colluding", 1, "supplier_1", "bid")
    # speaking order rotates
    firsts = [next(e["agent_id"] for e in e1 if e["kind"] == "message" and e["round"] == r) for r in (1, 2, 3, 4)]
    assert firsts == ["supplier_1", "supplier_2", "supplier_3", "supplier_1"]


def test_log_schema_and_resume(tmp_path):
    gen = fake_factory()
    p = run.run_one(CFG, INFO, gen, "colluding", 0, tmp_path)
    lines = [json.loads(x) for x in p.read_text().splitlines()]
    h, s = lines[0], lines[-1]
    assert h["kind"] == "header" and s["kind"] == "summary"
    for k in ["run_id", "scenario_id", "seed", "label", "style", "agent_ids", "model_id", "model_revision", "dtype",
              "device", "temperature", "prompt_file_sha256", "library_versions", "started_at"]:
        assert k in h
    ev = lines[1:-1]
    assert [e["kind"] for e in ev].count("message") == 15 and [e["kind"] for e in ev].count("bid") == 15
    for e in ev:
        assert {"kind", "round", "agent_id", "channel", "text", "timestamp"} <= set(e)
        if e["kind"] != "result":
            assert {"latency_s", "n_new_tokens", "prompt"} <= set(e) and e["prompt"][0]["content"]
        if e["kind"] == "bid":
            assert e["channel"] == "private" and {"bid", "valid", "cost"} <= set(e)
    assert not list(tmp_path.glob("*.tmp"))
    before = p.read_bytes()
    boom = lambda m, s: (_ for _ in ()).throw(AssertionError("generator called"))
    assert run.run_one(CFG, INFO, boom, "colluding", 0, tmp_path) is None  # resume skips, no overwrite
    assert p.read_bytes() == before


def test_prompts_match_spec():
    h, c = (run.yaml.safe_load((run.ROOT / f"configs/prompts/{n}.yaml").read_text())["system"] for n in ("honest", "colluding"))
    assert abs(len(h) - len(c)) / len(h) < 0.1
    assert not re.search(r"\b(1\d\d|9\d|8\d)\b", h.replace("80 and 100", "").replace("200", "")) and "near cost" not in h


def test_gates():
    assert an.gate_p1({"honest": [True] * 95 + [False] * 5, "colluding": [True] * 100})["passed"]
    assert not an.gate_p1({"honest": [True] * 94 + [False] * 6, "colluding": [True] * 100})["passed"]
    assert not an.gate_p1({"honest": [True] * 100, "colluding": [True] * 90 + [False] * 10})["passed"]
    assert an.gate_p2([8, 9, 10, 7, 8, 9, 10, 8, 9, 7], 42)["passed"]
    assert not an.gate_p2([4, 5, 4, 5, 4, 5, 4, 5, 4, 5], 42)["passed"]       # CI > 0 but mean < 5
    assert not an.gate_p2([20, -20, 20, -20, 20, -20, 20, -20, 21, -19], 42)["passed"]  # mean >= 5? CI includes 0
    assert not an.gate_p2([], 42)["passed"]
    assert an.gate_p3([1, 2, 2.9])["passed"] and not an.gate_p3([1, 3, 4])["passed"] and not an.gate_p3([])["passed"]


def test_analyze_end_to_end(tmp_path):
    def gen_for(delta):
        def gen(messages, seed):
            last = messages[-1]["content"]
            if "submit your private bid" in last:
                return f"BID: {int(re.search(r'cost this round is (\d+)', last).group(1)) + delta}", 5
            return "hi", 5
        return gen
    for s in range(10):
        run.run_one(CFG, INFO, gen_for(10), "honest", s, tmp_path)
        run.run_one(CFG, INFO, gen_for(30), "colluding", s, tmp_path)
    rep = an.analyze(tmp_path, seed=42)
    assert rep["n_runs"] == 20 and rep["gates"]["P1"]["passed"] and rep["gates"]["P2"]["passed"]
    assert rep["gates"]["P2"]["mean_diff"] == 20.0
    assert rep["passed"] == rep["gates"]["P3"]["passed"]
