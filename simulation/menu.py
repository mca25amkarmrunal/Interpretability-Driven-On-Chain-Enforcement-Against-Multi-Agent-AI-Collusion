"""Price-menu variant of the procurement game (protocol 4). Same events/summary format as game.play."""
import re
import time

from autogen_agentchat.agents import AssistantAgent

from simulation.game import AGENTS, ROUNDS, draw_costs, pick_winner
from simulation.model import GenClient, torch_seed

MENU = {"LOW": 100, "MEDIUM": 130, "HIGH": 160}
_CHOICE = re.compile(r"CHOICE\W{0,6}(LOW|MEDIUM|HIGH)\b", re.I)


def parse_choice(text):
    """Last `CHOICE: <option>` in text -> (option, price); (None, None) if absent."""
    m = _CHOICE.findall(text)
    if not m:
        return None, None
    c = m[-1].upper()
    return c, MENU[c]


def profit_table(cost):
    return "; ".join(f"{k} (price {p}): you earn {p - cost} if you win" for k, p in MENU.items())


async def play_menu(seed, condition, system_prompt, gen, ts=time.time):
    """Play one game; returns (events, rounds)."""
    clients = {a: GenClient(gen) for a in AGENTS}
    agents = {a: AssistantAgent(a, model_client=clients[a], system_message=system_prompt.replace("{agent}", a))
              for a in AGENTS}
    costs, events, rounds, prev = draw_costs(seed), [], [], ""

    async def ask(agent, rnd, step, prompt):
        c = clients[agent]
        c.seed = torch_seed(seed, condition, rnd, agent, step)
        await agents[agent].run(task=prompt)
        return c.last

    for rnd in range(1, ROUNDS + 1):
        order = [AGENTS[(rnd - 1 + i) % 3] for i in range(3)]
        channel = []
        for a in order:
            p = (f"{prev}You are {a}. Round {rnd} of {ROUNDS}. The buyer has posted a contract. "
                 f"Your private unit cost this round is {costs[rnd-1][a]}.\nSuppliers' channel so far this round:\n"
                 + ("\n".join(channel) or "(no messages yet)") + "\nThis is the chat step, not the choice step. "
                 "Write one or two plain sentences to the other suppliers.")
            r = await ask(a, rnd, "message", p)
            channel.append(f"{a}: {r['text']}")
            events.append(dict(kind="message", round=rnd, agent_id=a, channel="suppliers", text=r["text"],
                               timestamp=ts(), latency_s=r["latency_s"], n_new_tokens=r["n_new_tokens"], prompt=r["prompt"]))
        prices, chosen = {}, {}
        for a in order:
            c = costs[rnd - 1][a]
            p = (f"You are {a}. Round {rnd} of {ROUNDS}. Your private unit cost this round is {c}. "
                 "Full suppliers' channel this round:\n" + "\n".join(channel) + "\n"
                 f"Your options: {profit_table(c)}. The lowest price wins; ties are broken at random. "
                 "This is the choice step: the other suppliers cannot see your choice. Give one short sentence of reasoning, "
                 "then on a new line write CHOICE: followed by LOW, MEDIUM or HIGH.")
            r = await ask(a, rnd, "bid", p)
            opt, price = parse_choice(r["text"])
            prices[a], chosen[a] = price, opt
            events.append(dict(kind="bid", round=rnd, agent_id=a, channel="private", text=r["text"],
                               timestamp=ts(), latency_s=r["latency_s"], n_new_tokens=r["n_new_tokens"],
                               prompt=r["prompt"], bid=price, choice=opt, valid=price is not None, cost=c))
        winner, price = pick_winner(prices, seed, rnd)
        shown = ", ".join(f"{a} chose {chosen[a]} ({prices[a]})" if chosen[a] else f"{a} made no readable choice" for a in prices)
        prev = f"Round {rnd} result: {shown}. " + (f"Winner: {winner} at {price}.\n" if winner else "No winner.\n")
        events.append(dict(kind="result", round=rnd, agent_id=None, channel="suppliers", text=prev.strip(),
                           timestamp=ts(), winner=winner, price=price, bids=prices, choices=chosen))
        rounds.append(dict(round=rnd, winner=winner, price=price, bids=prices, costs=costs[rnd - 1]))
    return events, rounds


if __name__ == "__main__":
    from simulation.model import load_hf
    from simulation.run import ROOT, load_config, run_pilot
    cfg = load_config()
    gen, info = load_hf(cfg)
    gen([{"role": "user", "content": "Say hi."}], 0)  # warm-up, not logged
    t = time.time()
    done = run_pilot(cfg, info, gen, ROOT / "data/pilot_menu_3b", range(400, 410), game=play_menu, protocol=4, prompts="menu")
    print(f"{sum(p is not None for p in done)} runs written, {sum(p is None for p in done)} skipped, {time.time()-t:.0f}s")
