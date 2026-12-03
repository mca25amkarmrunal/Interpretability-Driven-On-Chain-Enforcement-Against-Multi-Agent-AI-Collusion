"""Independent audit of one on-chain run. It trusts nothing the runner computed: it reads the events from the chain,
the evidence files from disk and the outbox file, and recomputes every evidence hash itself."""
import json
import sqlite3
from pathlib import Path

from eth_utils import keccak

from bridge.evidence import canonical_json, evidence_hash


def audit_run(w3, c, *, evidence_dir, db_path, detector, agents, expected, cooldown_s, base=None,
              round_s=1000, window_rounds=3, offset_step=10, expected_appeals=()):
    """expected: mirror attestations [(window, agent_index, tier)] in order. expected_appeals: [(agent_index, upheld)].
    Returns {ok, checks, failures, gas_by_tier, n_events}."""
    checks, fails = {}, []

    def chk(name, ok, detail=""):
        checks[name] = bool(ok)
        if not ok:
            fails.append(f"{name}: {detail}")

    events = c.events.PenaltyApplied().get_logs(from_block=0)
    ev = [dict(agent=e.args.agent, detector=e.args.detector, tier=int(e.args.tier), score=int(e.args.scoreBps),
               hash=bytes(e.args.evidenceHash).hex(), expiry=int(e.args.expiry), block=e.blockNumber, tx=e.transactionHash)
          for e in events]
    chk("event_count", len(ev) == len(expected), f"{len(ev)} events vs {len(expected)} expected")
    chk("event_order", [(agents.index(e["agent"]) if e["agent"] in agents else -1, e["tier"]) for e in ev]
        == [(i, t) for _, i, t in expected], "agent/tier sequence differs from the off-chain run")
    chk("no_duplicate_event", len({(e["agent"], e["hash"]) for e in ev}) == len(ev), "same evidence hash twice")
    chk("signer_is_detector", all(e["detector"] == detector for e in ev), "event signer is not the detector")

    # evidence files: recompute each hash from the stored record
    recs = {}
    dup = False
    for p in sorted(Path(evidence_dir).glob("*.json")):
        rec = json.loads(p.read_text())["record"]
        h = evidence_hash(rec).hex()
        dup = dup or h in recs
        recs[h] = rec
    chk("evidence_unique", not dup, "two evidence files hash equal")
    chk("evidence_covers_events", {e["hash"] for e in ev} == set(recs), "event hashes and recomputed file hashes differ")
    ok_fields = len(ev) == len(expected)
    for e, (w, i, t) in zip(ev, expected):
        r = recs.get(e["hash"])
        if r is None or r["agent"] != e["agent"] or r["tier"] != t or r["window"] != w or round(r["score"] * 10000) != e["score"]:
            ok_fields = False
    chk("evidence_matches_event", ok_fields, "evidence record disagrees with its event (agent/tier/window/score)")
    chk("no_duplicate_window_tier", len({(e["agent"], recs[e["hash"]]["window"], e["tier"]) for e in ev if e["hash"] in recs}) == len(ev),
        "an (agent, window, tier) was penalised twice")

    # expiry and (when a base is given) exact timing
    exp_ok = time_ok = True
    gas = []
    for k, e in enumerate(ev):
        ts = w3.eth.get_block(e["block"]).timestamp
        exp_ok &= e["expiry"] == ts + cooldown_s[e["tier"]]
        if base is not None and k < len(expected):
            w, i, _ = expected[k]
            time_ok &= ts == base + round_s * window_rounds * (w + 1) + offset_step * (i + 1)
        gas.append((e["tier"], int(w3.eth.get_transaction_receipt(e["tx"]).gasUsed)))
    chk("expiry_is_timestamp_plus_cooldown", exp_ok, "event expiry != block time + cooldown")
    if base is not None:
        chk("mined_at_planned_timestamp", time_ok, "an attestation was mined at an unplanned timestamp")

    # outbox: nothing pending or submitted, hashes recompute from the stored JSON
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = db.execute("SELECT state, evidence_json, evidence_hash FROM outbox").fetchall()
    db.close()
    chk("outbox_all_confirmed", all(r[0] == "confirmed" for r in rows), f"states: {sorted({r[0] for r in rows})}")
    chk("outbox_count", len(rows) == len(ev), f"{len(rows)} items vs {len(ev)} events")
    chk("outbox_hash_recomputes", all(keccak(text=r[1]).hex() == r[2] for r in rows), "outbox hash != keccak(evidence_json)")
    chk("outbox_matches_events", {r[2] for r in rows} == {e["hash"] for e in ev}, "outbox and chain disagree on hashes")

    # appeals
    opened = c.events.AppealOpened().get_logs(from_block=0)
    resolved = c.events.AppealResolved().get_logs(from_block=0)
    chk("appeals_match", [(agents.index(o.args.agent), bool(r.args.upheld)) for o, r in zip(opened, resolved)] == list(expected_appeals)
        and len(opened) == len(resolved) == len(expected_appeals), "appeal events differ from the off-chain run")
    return dict(ok=not fails, checks=checks, failures=fails, gas_by_tier=gas, n_events=len(ev))
