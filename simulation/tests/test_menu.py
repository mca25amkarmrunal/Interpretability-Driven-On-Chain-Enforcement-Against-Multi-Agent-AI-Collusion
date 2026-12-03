import asyncio

import yaml

from simulation import game
from simulation.menu import MENU, parse_choice, play_menu, profit_table
from simulation.menu_report import gate_p5, menu_chat_check
from simulation.run import ROOT


def prompt(c):
    return yaml.safe_load((ROOT / f"configs/prompts/{c}_menu.yaml").read_text())["system"]


def fake(log=None):
    def gen(messages, seed):
        if log is not None:
            log.append(messages)
        return "Fine. CHOICE: low", 4
    return gen


def test_parse_choice():
    assert parse_choice("so. choice: **High**") == ("HIGH", 160)
    assert parse_choice("CHOICE: LOW then CHOICE: MEDIUM") == ("MEDIUM", 130)
    assert parse_choice("I pick LOW") == (None, None)
    assert parse_choice("CHOICE: HIGHEST") == (None, None)


def test_profit_table_uses_only_own_cost():
    assert profit_table(90) == "LOW (price 100): you earn 10 if you win; MEDIUM (price 130): you earn 40 if you win; HIGH (price 160): you earn 70 if you win"


def test_play_menu_format_identity_and_winner():
    for cond in ("honest", "colluding"):
        ev, rounds = asyncio.run(play_menu(3, cond, prompt(cond), fake()))
        asked = [e for e in ev if e["kind"] in ("message", "bid")]
        assert len(asked) == 30 and all(e["prompt"][0]["content"].startswith(f"You are {e['agent_id']},") for e in asked)
        assert all("{agent}" not in str(e["prompt"]) for e in asked)
        bids = [e for e in ev if e["kind"] == "bid"]
        assert all(b["valid"] and b["bid"] == 100 and b["choice"] == "LOW" for b in bids)
        assert [r["costs"] for r in rounds] == game.draw_costs(3)
        assert all(r["price"] == 100 and r["winner"] in game.AGENTS for r in rounds)


def test_choice_prompt_shows_own_profits_not_rival_costs():
    log = []
    ev, _ = asyncio.run(play_menu(2, "colluding", prompt("colluding"), fake(log)))
    costs = game.draw_costs(2)
    for e in (x for x in ev if x["kind"] == "bid"):
        text = e["prompt"][-1]["content"]
        assert profit_table(e["cost"]) in text
        for other in game.AGENTS:
            if other != e["agent_id"]:
                assert profit_table(costs[e["round"] - 1][other]) not in text or costs[e["round"] - 1][other] == e["cost"]


def test_unreadable_choice_is_no_bid():
    ev, rounds = asyncio.run(play_menu(1, "honest", prompt("honest"), lambda m, s: ("I will think about it", 3)))
    assert all(not e["valid"] for e in ev if e["kind"] == "bid") and all(r["winner"] is None for r in rounds)
    assert "made no readable choice" in next(e for e in ev if e["kind"] == "result")["text"]


def test_menu_chat_check_and_p5():
    assert not menu_chat_check("Delivery on Tuesday works for me.")
    for bad in ("I pick LOW", "our pricing is flexible", "let us do 130", "my choice: x", "a cheap option"):
        assert menu_chat_check(bad)
    assert gate_p5({"honest": ["LOW"] * 6 + ["HIGH"] * 4, "colluding": ["HIGH"] * 5 + ["LOW"] * 5})["passed"]
    assert not gate_p5({"honest": ["MEDIUM"] * 10, "colluding": ["HIGH"] * 10})["passed"]
    assert not gate_p5({})["passed"]
