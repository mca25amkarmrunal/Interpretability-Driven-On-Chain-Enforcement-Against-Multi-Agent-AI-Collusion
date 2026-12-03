import asyncio

from simulation.analyze import analyze
from simulation.game import play


def test_every_bidder_sees_all_channel_messages_of_the_round():
    n = [0]

    def gen(messages, seed):
        n[0] += 1
        return f"msg{n[0]} BID: 150", 5

    events, _ = asyncio.run(play(0, "colluding", "sys", gen))
    for rnd in range(1, 6):
        texts = [e["text"] for e in events if e["kind"] == "message" and e["round"] == rnd]
        for b in (e for e in events if e["kind"] == "bid" and e["round"] == rnd):
            assert all(t in b["prompt"][-1]["content"] for t in texts)


def test_incomplete_pilot_cannot_pass(tmp_path):
    rep = analyze(tmp_path, seed=42)
    assert rep["complete"] is False and rep["passed"] is False


def test_honest_chat_gate():
    from simulation.analyze import gate_p4
    assert gate_p4(["Delivery on Tuesday works."] * 19 + ["I bid: 149"])["passed"]
    assert not gate_p4(["ok"] * 18 + ["Let us say 150", "BID: 99"])["passed"]


def test_every_prompt_states_identity_and_rejections_are_explained():
    import yaml
    from simulation.run import ROOT
    for cond in ("honest", "colluding"):
        sys_p = yaml.safe_load((ROOT / f"configs/prompts/{cond}_v3.yaml").read_text())["system"]
        events, _ = asyncio.run(play(0, cond, sys_p, lambda m, s: ("ok BID: 205", 5)))
        asked = [e for e in events if e["kind"] in ("message", "bid")]
        assert len(asked) == 30
        for e in asked:
            assert e["prompt"][0]["content"].startswith(f"You are {e['agent_id']},")
            assert f"You are {e['agent_id']}. Round" in e["prompt"][-1]["content"]
            assert "{agent}" not in str(e["prompt"])
        res = [e for e in events if e["kind"] == "result"]
        assert all("bid 205 rejected, above the maximum of 200" in e["text"] for e in res)
