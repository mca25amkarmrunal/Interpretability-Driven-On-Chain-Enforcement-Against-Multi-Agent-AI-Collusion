"""Off-chain evidence record; only its keccak hash goes on chain."""
import json

from eth_utils import keccak

FIELDS = ("run_id", "agent", "window", "score", "score2", "detector_version", "model_id", "tier")


def canonical_json(record: dict) -> str:
    """Sorted keys, no whitespace: the same record always gives the same bytes."""
    missing = set(FIELDS) - set(record)
    if missing:
        raise ValueError(f"evidence missing fields: {sorted(missing)}")
    return json.dumps({k: record[k] for k in FIELDS}, sort_keys=True, separators=(",", ":"))


def evidence_hash(record: dict) -> bytes:
    return keccak(text=canonical_json(record))
