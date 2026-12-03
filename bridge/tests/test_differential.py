"""Random operations on the real contract and on market/state.py must agree on every revert name and every view."""
import random

import pytest
from eth_account import Account

from bridge.deploy import account_for, transact
from market import state as S

GOV_ERR = "AccessControlUnauthorizedAccount"


@pytest.mark.parametrize("seed", range(6))
def test_mirror_matches_contract(env, seed):
    rnd = random.Random(seed)
    w3, chain = env.w3, env.w3.eth.chain_id
    gov, stranger = account_for("governor", chain), Account.create()
    agents = [Account.create() for _ in range(3)]  # the third is never registered
    for a in agents + [stranger]:
        w3.provider.make_request("hardhat_setBalance", [a.address, hex(10**20)])
    c = env.c
    for a in agents[:2]:
        transact(w3, gov, c.functions.registerAgent(a.address))
    f = c.functions
    m = S.EnforcerState(f.flagCooldown().call(), f.throttleCooldown().call(), f.freezeCooldown().call(),
                        f.throttledMaxOrderBps().call())
    for a in agents[:2]:
        m.register_agent(a.address)
    now = w3.eth.get_block("latest")["timestamp"]
    maxcd, used, seen = max(m.cooldown.values()), [b"\1" * 32], {"ok": 0}

    for step in range(220):
        a, dt = rnd.choice(agents if rnd.random() < .15 else agents[:2]), rnd.choice([1, 1, 2, rnd.randint(1, maxcd), m.cooldown[rnd.randint(1, 3)]])
        op = rnd.choice(["attest"] * 5 + ["appeal", "resolve", "lift"])
        # land exactly on an expiry sometimes (boundary >=)
        exp = m.expiry_of(a.address)
        ts = exp + rnd.choice([-1, 0, 1]) if exp > now + 1 and rnd.random() < .35 else now + dt
        ts = max(ts, now + 1)
        w3.provider.make_request("evm_setNextBlockTimestamp", [ts])
        sender = gov if rnd.random() < .9 else stranger
        if op == "attest":
            nonce = m.nonce_of(a.address) + (rnd.random() < .1)
            ev = rnd.choice(used) if rnd.random() < .12 else b"\0" * 32 if rnd.random() < .04 else rnd.randbytes(32)
            used.append(ev)
            tier = rnd.choice([1, 2, 3, 3, 0, 4]) if rnd.random() < .3 else min(3, int(m.status_of(a.address, ts)) + 1)
            score = 10001 if rnd.random() < .04 else rnd.randint(0, 10000)
            dl = ts + rnd.choice([-1, 0, 1]) if rnd.random() < .15 else ts + 100
            good = rnd.random() > .06
            att = {"agent": a.address, "tier": tier, "scoreBps": score, "nonce": nonce, "evidenceHash": ev, "deadline": dl}
            enf = env.enforcer
            detector, enf.detector = enf.detector, enf.detector if good else stranger
            try:
                sig = enf.sign(att)
            finally:
                enf.detector = detector
            fn, who = f.attest(tuple(att.values()), sig), stranger
            mir = lambda: m.attest(a.address, tier, score, nonce, ev, dl, ts, good)
        elif op == "appeal":
            fn, who, mir = f.appeal(b"\2" * 32), a, lambda: m.appeal(a.address, ts)
        elif op == "resolve":
            up = rnd.random() < .5
            fn, who = f.resolveAppeal(a.address, up), sender
            mir = lambda: m.resolve_appeal(a.address, up, ts, sender is gov)
        else:
            fn, who = f.lift(a.address, b"\3" * 32), sender
            mir = lambda: m.lift(a.address, ts, sender is gov)
        try:
            mir(); want = None
        except S.EnforcerError as e:
            want = type(e).__name__
        got = execute(w3, c, who, fn)
        assert (GOV_ERR if want == "Unauthorized" else want) == got, (step, op, want, got)
        seen[want or "ok"] = seen.get(want or "ok", 0) + 1
        now = w3.eth.get_block("latest")["timestamp"]
        assert now == ts
        for x in agents:
            x = x.address
            assert (f.nonceOf(x).call(), f.expiryOf(x).call(), f.statusOf(x).call(), f.canTrade(x).call(), f.maxOrderBps(x).call(), f.isRegistered(x).call()) == \
                (m.nonce_of(x), m.expiry_of(x), int(m.status_of(x, now)), m.can_trade(x, now), m.max_order_bps(x, now), m.is_registered(x)), (step, op)
    assert seen["ok"] > 30 and len(seen) > 6, seen
    COVER.update(seen)


COVER = {}


def execute(w3, c, who, fn):
    """Send without gas estimation so a revert is mined at the chosen timestamp; return its error name or None."""
    tx = fn.build_transaction({"from": who.address, "nonce": w3.eth.get_transaction_count(who.address),
                               "gas": 500_000, "gasPrice": w3.eth.gas_price * 2})
    raw = who.sign_transaction(tx).raw_transaction
    # Hardhat automine reports the revert reason in the RPC error but still mines the failed transaction.
    r = w3.provider.make_request("eth_sendRawTransaction", [w3.to_hex(raw)])
    if "error" not in r:
        return None
    data = r["error"].get("data")
    data = data.get("data") if isinstance(data, dict) else data
    return next(e["name"] for e in c.abi if e["type"] == "error" and
                w3.keccak(text=f"{e['name']}({','.join(i['type'] for i in e['inputs'])})")[:4].hex() == data[2:10])


def test_every_contract_error_was_hit():
    """Runs after the parametrised cases: the fuzz must actually reach the interesting reverts."""
    if not COVER:
        pytest.skip("fuzz not run")
    need = {"NotRegistered", "InvalidTier", "InvalidScore", "SignatureExpired", "ZeroEvidence", "BadNonce", "EvidenceAlreadyUsed",
            "BadSigner", "NotAnEscalation", "FreezeRequiresThrottle", "NotPenalised", "AppealAlreadyFiled", "NoOpenAppeal", "Unauthorized"}
    assert not need - set(COVER), need - set(COVER)
