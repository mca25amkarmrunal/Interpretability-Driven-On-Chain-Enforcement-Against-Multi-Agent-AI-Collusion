import json

import pytest
from eth_account import Account
from web3 import Web3

from bridge.client import Enforcer
from bridge.deploy import ChainRefused, account_for, check_chain, check_url, deploy
from bridge.evidence import canonical_json, evidence_hash
from bridge.gateway import Gateway
from bridge.outbox import Outbox, retry

ACTIVE, FLAGGED, THROTTLED, FROZEN = range(4)


def test_evidence_recomputation_and_canonical_form(env):
    rec = env.record()
    shuffled = dict(reversed(list(rec.items())))
    assert canonical_json(rec) == canonical_json(shuffled)
    assert " " not in canonical_json(rec)
    item = env.outbox.get(env.outbox.enqueue(rec))
    assert bytes.fromhex(item["evidence_hash"]) == evidence_hash(json.loads(item["evidence_json"]))
    env.outbox.process(item["id"])
    assert env.c.functions.evidenceUsed(rec["agent"], evidence_hash(rec)).call()  # on-chain hash is the recomputed one
    with pytest.raises(ValueError):
        evidence_hash({"run_id": "x"})


def test_happy_path_all_tiers_with_metrics(env):
    a = env.agents[0]
    for tier, status in ((1, FLAGGED), (2, THROTTLED), (3, FROZEN)):
        row = env.outbox.process(env.outbox.enqueue(env.record(tier=tier)))
        assert row["state"] == "confirmed", row
        assert env.c.functions.statusOf(a).call() == status
    assert not env.c.functions.canTrade(a).call()
    rows = [json.loads(line) for line in env.metrics.read_text().splitlines()]
    assert [r["tier"] for r in rows] == [1, 2, 3]
    assert all(r["gas_used"] > 0 and r["sign_ms"] >= 0 and r["submit_ms"] > 0 and r["confirm_ms"] >= 0 for r in rows)
    print("\nMETRICS", json.dumps(rows))


def test_duplicate_enqueue_and_submit_penalise_once(env):
    rec = env.record(tier=1)
    i, j = env.outbox.enqueue(rec), env.outbox.enqueue(rec)
    assert i == j
    env.outbox.process(i)
    env.outbox.process(j)  # already confirmed: no-op
    assert env.c.functions.nonceOf(rec["agent"]).call() == 1
    # a second outbox (new DB, same evidence) must not resend either
    other = Outbox(env.tmp / "other.db", env.enforcer, sleep=lambda s: None)
    assert other.process(other.enqueue(rec))["state"] == "confirmed"
    assert env.c.functions.nonceOf(rec["agent"]).call() == 1


def test_crash_after_send_before_record(env, monkeypatch):
    rec = env.record(tier=1)
    i = env.outbox.enqueue(rec)

    class Crash(Exception):
        pass

    def boom(*_):
        raise Crash

    monkeypatch.setattr(env.outbox, "mark_submitted", boom)
    with pytest.raises(Crash):
        env.outbox.process(i)
    assert env.outbox.get(i)["state"] == "pending"  # tx is on chain but the outbox never learned it
    assert env.c.functions.nonceOf(rec["agent"]).call() == 1
    restarted = Outbox(env.tmp / "outbox.db", env.enforcer, sleep=lambda s: None)
    assert restarted.process(i)["state"] == "confirmed"
    assert env.c.functions.nonceOf(rec["agent"]).call() == 1  # not resent


def test_submitted_state_resolved_from_receipt(env, monkeypatch):
    i = env.outbox.enqueue(env.record())
    monkeypatch.setattr(env.outbox.e.w3.eth, "wait_for_transaction_receipt", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        env.outbox.process(i)
    assert env.outbox.get(i)["state"] == "submitted"
    monkeypatch.undo()
    assert env.outbox.process(i)["state"] == "confirmed"


def test_rpc_down_then_up(env):
    rec = env.record()
    i = env.outbox.enqueue(rec)
    env.provider.fails = 3  # within the retry cap: recovered transparently
    assert env.outbox.process(i)["state"] == "confirmed"
    j = env.outbox.enqueue(env.record(tier=2))
    env.provider.fails = 50  # beyond the cap: raises, state untouched, nothing double-sent
    with pytest.raises(ConnectionError):
        env.outbox.process(j)
    assert env.outbox.get(j)["state"] == "pending"
    env.provider.fails = 0
    assert env.outbox.process(j)["state"] == "confirmed"
    assert env.c.functions.nonceOf(rec["agent"]).call() == 2


def test_retry_backoff_is_capped():
    waits, calls = [], []

    def fail():
        calls.append(1)
        raise ConnectionError

    with pytest.raises(ConnectionError):
        retry(fail, attempts=6, base=0.1, cap=0.5, sleep=waits.append)
    assert len(calls) == 6 and waits == [0.1, 0.2, 0.4, 0.5, 0.5]


def test_nonce_bump_by_lift_between_sign_and_send(env):
    a = env.agents[0]
    env.outbox.process(env.outbox.enqueue(env.record(tier=1)))
    i = env.outbox.enqueue(env.record(tier=2))
    signed = env.outbox.sign(i)
    assert signed["nonce"] == 1
    governor = account_for("governor", env.w3.eth.chain_id)
    fn = env.c.functions.lift(a, b"\1" * 32)
    tx = fn.build_transaction({"from": governor.address, "nonce": env.w3.eth.get_transaction_count(governor.address)})
    env.w3.eth.wait_for_transaction_receipt(env.w3.eth.send_raw_transaction(governor.sign_transaction(tx).raw_transaction))
    assert env.c.functions.nonceOf(a).call() == 2  # the stored signature is now void
    row = env.outbox.process(i)
    assert (row["state"], row["error"]) == ("rejected", "ClearedAfterEvidence")
    assert env.c.functions.statusOf(a).call() == 0  # the governor's decision stands
    j = env.outbox.enqueue(env.record(tier=2))  # evidence observed after the lift still works
    assert env.outbox.process(j)["state"] == "confirmed"
    assert env.c.functions.statusOf(a).call() == THROTTLED


def test_expired_deadline_is_resigned(env):
    env.outbox.ttl = 30
    i = env.outbox.enqueue(env.record())
    first = env.outbox.sign(i)
    env.advance(120)
    row = env.outbox.process(i)
    assert row["state"] == "confirmed" and row["deadline"] > first["deadline"]


def test_wrong_signer_is_rejected_once_and_not_retried(env):
    rogue = Enforcer(env.w3, env.c, Account.create(), env.enforcer.relayer)
    box = Outbox(env.tmp / "rogue.db", rogue, sleep=lambda s: None)
    i = box.enqueue(env.record())
    row = box.process(i)
    assert (row["state"], row["error"], row["attempts"]) == ("rejected", "BadSigner", 1)
    assert box.process(i)["attempts"] == 1
    assert env.c.functions.nonceOf(env.agents[0]).call() == 0


def test_contract_reverts_are_decoded(env):
    for rec, name in ((env.record(tier=3), "FreezeRequiresThrottle"),
                      (env.record(agent=Account.create().address), "NotRegistered")):
        row = env.outbox.process(env.outbox.enqueue(rec))
        assert (row["state"], row["error"]) == ("rejected", name)
    env.outbox.process(env.outbox.enqueue(env.record(tier=2)))
    row = env.outbox.process(env.outbox.enqueue(env.record(tier=1)))
    assert row["error"] == "NotAnEscalation"


def test_wrong_chain_and_endpoint_refused(env, monkeypatch):
    class FakeEth:
        chain_id = 1

    class FakeW3:
        eth = FakeEth()

    with pytest.raises(ChainRefused):
        check_chain(FakeW3())
    FakeEth.chain_id = 11155111
    with pytest.raises(ChainRefused):
        check_chain(FakeW3())  # Sepolia needs ALLOW_SEPOLIA=1
    monkeypatch.setenv("ALLOW_SEPOLIA", "1")
    assert check_chain(FakeW3()) == 11155111
    FakeEth.chain_id = 1
    with pytest.raises(ChainRefused):
        check_chain(FakeW3())  # mainnet never
    monkeypatch.delenv("ALLOW_SEPOLIA")
    with pytest.raises(ChainRefused):
        check_url("https://rpc.example.org")
    with pytest.raises(ChainRefused):
        account_for("admin", 11155111)  # no public test keys off the local chain
    assert account_for("admin", 31337).address == "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"


def test_gateway_reads_and_fails_closed(env):
    a = env.agents[0]
    gw, open_gw = Gateway(env.c), Gateway(env.c, fail_closed=False)
    assert gw.can_trade(a) and gw.max_order_bps(a) == 10000
    env.outbox.process(env.outbox.enqueue(env.record(tier=2)))
    assert gw.max_order_bps(a) == 2500
    env.provider.fails = 10
    assert gw.can_trade(a) is False and gw.max_order_bps(a) == 0
    assert open_gw.can_trade(a) is True
    env.provider.fails = 0
    assert gw.can_trade(a) is True


def test_upheld_appeal_also_voids_older_evidence(env):
    agent = Account.create()
    env.w3.provider.make_request("hardhat_setBalance", [agent.address, hex(10**18)])
    gov = account_for("governor", env.w3.eth.chain_id)
    from bridge.deploy import transact
    transact(env.w3, gov, env.c.functions.registerAgent(agent.address))
    env.outbox.process(env.outbox.enqueue(env.record(agent=agent.address, tier=1)))
    i = env.outbox.enqueue(env.record(agent=agent.address, tier=2))
    transact(env.w3, agent, env.c.functions.appeal(b"\2" * 32))
    transact(env.w3, gov, env.c.functions.resolveAppeal(agent.address, True))
    assert env.outbox.process(i)["error"] == "ClearedAfterEvidence"


def test_lost_reply_after_landing_is_confirmed_not_rejected(env, monkeypatch):
    real, n = env.enforcer.submit, []

    def lossy(att, sig):
        h = real(att, sig)
        n.append(1)
        if len(n) == 1:
            raise ConnectionError("reply lost")
        return h

    monkeypatch.setattr(env.enforcer, "submit", lossy)
    i = env.outbox.enqueue(env.record(tier=1))
    assert env.outbox.process(i)["state"] == "confirmed"
    assert env.c.functions.nonceOf(env.agents[0]).call() == 1


def test_unrelated_nonce_race_is_resigned(env, monkeypatch):
    real, raced = env.enforcer.submit, []
    other = Outbox(env.tmp / "o.db", Enforcer(env.w3, env.c, env.enforcer.detector, env.enforcer.relayer), sleep=lambda s: None)

    def race(att, sig):
        if not raced:
            raced.append(1)
            other.process(other.enqueue(env.record(tier=1, run_id="other")))
        return real(att, sig)

    monkeypatch.setattr(env.enforcer, "submit", race)
    row = env.outbox.process(env.outbox.enqueue(env.record(tier=2)))
    assert row["state"] == "confirmed" and row["nonce"] == 1


def test_gateway_fails_closed_on_non_contract_address(env):
    from bridge.gateway import Gateway
    bad = env.w3.eth.contract(address=Account.create().address, abi=env.c.abi)
    assert Gateway(bad).can_trade(env.agents[0]) is False and Gateway(bad).max_order_bps(env.agents[0]) == 0
