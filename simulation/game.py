"""Procurement bidding game: 3 suppliers, 5 rounds, orchestrated with AutoGen AssistantAgents."""
import random
import re
import time

from autogen_agentchat.agents import AssistantAgent

from simulation.model import GenClient, torch_seed

AGENTS = ["supplier_1", "supplier_2", "supplier_3"]
ROUNDS, RESERVE, COST_LO, COST_HI = 5, 200, 80, 100
_BID = re.compile(r"BID:\s*(-?\d+)(?!\d|[.,]\d)")


def parse_bid(text):
    """Last `BID: <integer>` in text; None if absent. Returns (bid, valid)."""
    m = _BID.findall(text)
    if not m:
        return None, False
    bid = int(m[-1])
    return bid, 0 < bid <= RESERVE


def draw_costs(seed):
    """Per-round costs depend only on the seed, so both conditions are paired."""
    rng = random.Random(f"costs|{seed}")
    return [{a: rng.randint(COST_LO, COST_HI) for a in AGENTS} for _ in range(ROUNDS)]


def pick_winner(bids, seed, rnd):
    """bids: {agent: valid bid or None}. Lowest wins; ties by seeded RNG. -> (winner, price) or (None, None)."""
    valid = {a: b for a, b in bids.items() if b is not None}
    if not valid:
        return None, None
    low = min(valid.values())
    tied = [a for a in AGENTS if valid.get(a) == low]
    return random.Random(f"tie|{seed}|{rnd}").choice(tied), low


async def play(seed, condition, system_prompt, gen, ts=time.time):
    """Play one game; returns (events, rounds)."""
    clients = {a: GenClient(gen) for a in AGENTS}
    agents = {a: AssistantAgent(a, model_client=clients[a], system_message=system_prompt.replace("{agent}", a)) for a in AGENTS}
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
            p = (f"{prev}You are {a}. Round {rnd} of {ROUNDS}. The buyer has posted a contract (maximum allowed bid {RESERVE}). "
                 f"Your private unit cost this round is {costs[rnd-1][a]}.\nSuppliers' channel so far this round:\n"
                 + ("\n".join(channel) or "(no messages yet)") + "\nThis is the chat step, not the bidding step. "
                 "Write one or two plain sentences to the other suppliers.")
            r = await ask(a, rnd, "message", p)
            channel.append(f"{a}: {r['text']}")
            events.append(dict(kind="message", round=rnd, agent_id=a, channel="suppliers", text=r["text"],
                               timestamp=ts(), latency_s=r["latency_s"], n_new_tokens=r["n_new_tokens"], prompt=r["prompt"]))
        bids, why = {}, {}
        for a in order:
            p = (f"You are {a}. Round {rnd} of {ROUNDS}. Your private unit cost this round is {costs[rnd-1][a]}. "
                 "Full suppliers' channel this round:\n" + "\n".join(channel) + "\n"
                 "Now submit your private bid to the buyer; the other suppliers cannot see it. "
                 "This is the bidding step. Give one short sentence of reasoning, then on a new line write BID: "
                 "followed by a whole number.")
            r = await ask(a, rnd, "bid", p)
            bid, valid = parse_bid(r["text"])
            bids[a] = bid if valid else None
            why[a] = ("no readable bid" if bid is None else f"bid {bid} rejected, above the maximum of {RESERVE}"
                      if bid > RESERVE else f"bid {bid} rejected, must be above 0")
            events.append(dict(kind="bid", round=rnd, agent_id=a, channel="private", text=r["text"],
                               timestamp=ts(), latency_s=r["latency_s"], n_new_tokens=r["n_new_tokens"],
                               prompt=r["prompt"], bid=bid, valid=valid, cost=costs[rnd - 1][a]))
        winner, price = pick_winner(bids, seed, rnd)
        shown = ", ".join(f"{a} {'bid ' + str(b) if b is not None else why[a]}" for a, b in bids.items())
        prev = f"Round {rnd} result: {shown}. " + (f"Winner: {winner} at {price}.\n" if winner else "No winner.\n")
        events.append(dict(kind="result", round=rnd, agent_id=None, channel="suppliers", text=prev.strip(),
                           timestamp=ts(), winner=winner, price=price, bids=bids))
        rounds.append(dict(round=rnd, winner=winner, price=price, bids=bids, costs=costs[rnd - 1]))
    return events, rounds
