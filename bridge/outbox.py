"""Crash-safe outbox. States: pending -> submitted -> confirmed | rejected.
Before any (re)send we ask the chain whether the evidence is already used, so a penalty is never applied twice."""
import json
import sqlite3
import time

from web3.exceptions import TransactionNotFound

from bridge.client import ContractRevert
from bridge.evidence import canonical_json, evidence_hash

SCHEMA = """CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY, contract TEXT, run_id TEXT, agent TEXT, window INTEGER, tier INTEGER,
  score_bps INTEGER, evidence_json TEXT, evidence_hash TEXT,
  nonce INTEGER, deadline INTEGER, sig TEXT, sign_ms REAL,
  created_block INTEGER, tx_hash TEXT, state TEXT DEFAULT 'pending', error TEXT, attempts INTEGER DEFAULT 0,
  UNIQUE (contract, run_id, agent, window, tier))"""


def retry(fn, attempts=5, base=0.1, cap=1.0, sleep=time.sleep):
    """Retry on RPC/network failure (OSError covers connection and timeout errors) with capped exponential backoff."""
    for i in range(attempts):
        try:
            return fn()
        except OSError:
            if i == attempts - 1:
                raise
            sleep(min(cap, base * 2 ** i))


class Outbox:
    def __init__(self, db_path, enforcer, ttl=600, margin=5, metrics_path=None, sleep=time.sleep):
        self.db = sqlite3.connect(db_path)
        self.db.row_factory = sqlite3.Row
        self.db.execute(SCHEMA)
        self.e, self.ttl, self.margin, self.metrics_path, self.sleep = enforcer, ttl, margin, metrics_path, sleep
        self.contract = enforcer.c.address

    # ---- storage ----
    def enqueue(self, record: dict, observed_block=None) -> int:
        """Idempotent: the same (run_id, agent, window, tier) is stored once; the first record wins.
        observed_block = chain block when the evidence was observed (default: now). A later clear voids it."""
        if observed_block is None:
            observed_block = retry(lambda: self.e.w3.eth.block_number, sleep=self.sleep)
        a = (self.contract, record["run_id"], record["agent"], record["window"], record["tier"])
        self.db.execute(
            "INSERT OR IGNORE INTO outbox (contract, run_id, agent, window, tier, score_bps, evidence_json, evidence_hash, created_block)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (*a, min(10000, max(0, round(record["score"] * 10000))), canonical_json(record), evidence_hash(record).hex(), observed_block))
        self.db.commit()
        return self.db.execute("SELECT id FROM outbox WHERE contract=? AND run_id=? AND agent=? AND window=? AND tier=?", a).fetchone()[0]

    def get(self, item_id) -> dict:
        return dict(self.db.execute("SELECT * FROM outbox WHERE id=?", (item_id,)).fetchone())

    def _set(self, item_id, **cols):
        self.db.execute(f"UPDATE outbox SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), item_id))
        self.db.commit()

    def mark_submitted(self, item_id, tx_hash):
        self._set(item_id, state="submitted", tx_hash=tx_hash.hex())

    # ---- chain steps ----
    def _used(self, item):
        return retry(lambda: self.e.evidence_used(item["agent"], bytes.fromhex(item["evidence_hash"])), sleep=self.sleep)

    def sign(self, item_id) -> dict:
        """Sign (or re-sign) against the current nonce and a fresh deadline, and persist before any send."""
        item = self.get(item_id)
        nonce = retry(lambda: self.e.nonce_of(item["agent"]), sleep=self.sleep)
        now = retry(self.e.chain_time, sleep=self.sleep)
        if item["sig"] and item["nonce"] == nonce and item["deadline"] > now + self.margin:
            return item
        att = self._attestation(item, nonce, now + self.ttl)
        t0 = time.perf_counter()
        sig = self.e.sign(att)
        self._set(item_id, nonce=nonce, deadline=att["deadline"], sig=sig.hex(), sign_ms=(time.perf_counter() - t0) * 1000)
        return self.get(item_id)

    @staticmethod
    def _attestation(item, nonce, deadline) -> dict:
        return {"agent": item["agent"], "tier": item["tier"], "scoreBps": item["score_bps"], "nonce": nonce,
                "evidenceHash": bytes.fromhex(item["evidence_hash"]), "deadline": deadline}

    def process(self, item_id) -> dict:
        """Drive one item as far as it will go. RPC failure beyond the retry cap raises and leaves the state untouched."""
        item = self.get(item_id)
        if item["state"] == "submitted":
            self._resolve_submitted(item)
        item = self.get(item_id)
        if item["state"] != "pending":
            return item
        if self._used(item):  # an earlier send landed but was never recorded (crash) or someone else relayed it
            self._set(item_id, state="confirmed")
            return self.get(item_id)
        for attempt in range(3):
            item = self.sign(item_id)
            if retry(lambda: self.e.cleared_since(item["agent"], item["created_block"]), sleep=self.sleep):
                self._set(item_id, state="rejected", error="ClearedAfterEvidence")  # never undo a lift or upheld appeal
                return self.get(item_id)
            att = self._attestation(item, item["nonce"], item["deadline"])
            self._set(item_id, attempts=self.get(item_id)["attempts"] + 1)
            t0 = time.perf_counter()
            try:
                tx_hash = retry(lambda: self.e.submit(att, bytes.fromhex(item["sig"])), sleep=self.sleep)
                break
            except ContractRevert as exc:
                if self._used(item):  # an earlier send landed although its reply was lost
                    self._set(item_id, state="confirmed")
                    return self.get(item_id)
                if exc.name == "BadNonce" and attempt < 2:  # nonce raced: sign again, re-checking for a clear
                    continue
                self._set(item_id, state="rejected", error=exc.name)
                return self.get(item_id)
        submit_ms = (time.perf_counter() - t0) * 1000
        self.mark_submitted(item_id, tx_hash)
        receipt = retry(lambda: self.e.w3.eth.wait_for_transaction_receipt(tx_hash, timeout=30, poll_latency=0.01), sleep=self.sleep)
        confirm_ms = (time.perf_counter() - t0) * 1000 - submit_ms
        self._finish(item_id, receipt)
        self._log(item, submit_ms, confirm_ms, receipt.gasUsed)
        return self.get(item_id)

    def _resolve_submitted(self, item):
        try:
            receipt = retry(lambda: self.e.w3.eth.get_transaction_receipt(item["tx_hash"]), sleep=self.sleep)
        except TransactionNotFound:
            receipt = None
        if receipt is not None:
            self._finish(item["id"], receipt)
        elif self._used(item):
            self._set(item["id"], state="confirmed")
        else:  # dropped before mining: safe to send again
            self._set(item["id"], state="pending")

    def _finish(self, item_id, receipt):
        if receipt.status == 1 or self._used(self.get(item_id)):  # a duplicate send may revert after the first landed
            self._set(item_id, state="confirmed")
        else:
            self._set(item_id, state="rejected", error="ReceiptFailed")

    def _log(self, item, submit_ms, confirm_ms, gas):
        if not self.metrics_path:
            return
        row = {"action": "attest", "tier": item["tier"], "agent": item["agent"], "window": item["window"],
               "sign_ms": self.get(item["id"])["sign_ms"], "submit_ms": submit_ms, "confirm_ms": confirm_ms, "gas_used": gas}
        with open(self.metrics_path, "a") as f:
            f.write(json.dumps(row) + "\n")
