"""EIP-712 signing and submission of attestations. Names and types mirror CollusionEnforcer.sol."""
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils import keccak
from web3.exceptions import ContractCustomError, ContractLogicError

from bridge.deploy import check_chain

TYPES = {
    "Attestation": [
        {"name": "agent", "type": "address"}, {"name": "tier", "type": "uint8"},
        {"name": "scoreBps", "type": "uint16"}, {"name": "nonce", "type": "uint256"},
        {"name": "evidenceHash", "type": "bytes32"}, {"name": "deadline", "type": "uint64"},
    ]
}


class ContractRevert(Exception):
    """A decoded custom error from the contract. Never retry."""

    def __init__(self, name):
        super().__init__(name)
        self.name = name


def decode_revert(abi, exc) -> str:
    """Name of the custom error in exc, or 'Unknown' if it is not one of the contract's errors."""
    # ContractCustomError carries the hex string; Hardhat's ContractLogicError carries {"data": "0x..."}
    parts = [exc.data] if isinstance(getattr(exc, "data", None), str) else []
    parts += [a["data"] for a in exc.args if isinstance(a, dict) and isinstance(a.get("data"), str)]
    parts += [a for a in exc.args if isinstance(a, str)]
    data = next((p for p in parts if p.startswith("0x")), "")
    for e in abi:
        if e["type"] == "error":
            sig = f"{e['name']}({','.join(i['type'] for i in e.get('inputs', []))})"
            if data.startswith("0x" + keccak(text=sig).hex()[:8]):
                return e["name"]
    return "Unknown"


class Enforcer:
    def __init__(self, w3, contract, detector: Account, relayer: Account):
        self.w3, self.c, self.detector, self.relayer = w3, contract, detector, relayer
        self.chain_id = check_chain(w3)
        self.domain = {"name": "CollusionEnforcer", "version": "1", "chainId": self.chain_id,
                       "verifyingContract": contract.address}

    def sign(self, att: dict) -> bytes:
        msg = encode_typed_data(domain_data=self.domain, message_types=TYPES, message_data=att)
        return self.detector.sign_message(msg).signature

    def submit(self, att: dict, sig: bytes) -> bytes:
        """Send attest(). A contract revert raises ContractRevert (found by gas estimation, so no gas is spent)."""
        fn = self.c.functions.attest(att, sig)
        try:
            tx = fn.build_transaction({"from": self.relayer.address,
                                       "nonce": self.w3.eth.get_transaction_count(self.relayer.address, "pending")})
        except (ContractCustomError, ContractLogicError) as exc:
            raise ContractRevert(decode_revert(self.c.abi, exc)) from exc
        return self.w3.eth.send_raw_transaction(self.relayer.sign_transaction(tx).raw_transaction)

    # reads
    def evidence_used(self, agent, evidence_hash) -> bool:
        return self.c.functions.evidenceUsed(agent, evidence_hash).call()

    def nonce_of(self, agent) -> int:
        return self.c.functions.nonceOf(agent).call()

    def cleared_since(self, agent, block) -> bool:
        """True if a governor lifted, or upheld an appeal against, this agent's penalty after `block`."""
        q = dict(argument_filters={"agent": agent}, from_block=block + 1, to_block="latest")
        if self.w3.eth.block_number <= block:
            return False
        return bool(self.c.events.Lifted().get_logs(**q)) or any(
            e.args.upheld for e in self.c.events.AppealResolved().get_logs(**q))

    def chain_time(self) -> int:
        return self.w3.eth.get_block("latest").timestamp
