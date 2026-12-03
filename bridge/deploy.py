"""Local deployment, role setup and chain/key safety checks. Keys come only from the environment,
except Hardhat's public test keys, which are used only on chain 31337."""
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from eth_account import Account
from web3 import Web3

LOCAL_CHAIN, SEPOLIA_CHAIN = 31337, 11155111
ARTIFACT = Path(__file__).resolve().parents[1] / "contracts/artifacts/contracts/CollusionEnforcer.sol/CollusionEnforcer.json"
# Hardhat's documented public test mnemonic. Worthless keys, valid only for the local chain.
HARDHAT_MNEMONIC = "test test test test test test test test test test test junk"
ROLE_ENV = {"admin": "BRIDGE_ADMIN_KEY", "detector": "BRIDGE_DETECTOR_KEY", "governor": "BRIDGE_GOVERNOR_KEY",
            "relayer": "BRIDGE_RELAYER_KEY"}
ROLE_INDEX = {"admin": 0, "detector": 1, "governor": 2, "relayer": 3}


class ChainRefused(RuntimeError):
    pass


def load_artifact(path=ARTIFACT):
    art = json.loads(Path(path).read_text())
    return art["abi"], art["bytecode"]


def check_chain(w3: Web3) -> int:
    """31337 always; Sepolia only with ALLOW_SEPOLIA=1; anything else (mainnet included) refused."""
    chain_id = w3.eth.chain_id
    if chain_id == LOCAL_CHAIN or (chain_id == SEPOLIA_CHAIN and os.environ.get("ALLOW_SEPOLIA") == "1"):
        return chain_id
    raise ChainRefused(f"chain id {chain_id} refused")


def check_url(url: str) -> None:
    """Without ALLOW_SEPOLIA only loopback endpoints are accepted, so no request leaves this machine."""
    if os.environ.get("ALLOW_SEPOLIA") != "1" and urlparse(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ChainRefused(f"non-local RPC refused: {urlparse(url).hostname}")


def connect(url: str, timeout: float = 5) -> Web3:
    check_url(url)
    w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": timeout}))
    check_chain(w3)
    return w3


def account_for(role: str, chain_id: int):
    """Key from the role's env var; on 31337 only, fall back to Hardhat's public test key."""
    key = os.environ.get(ROLE_ENV[role])
    if key:
        return Account.from_key(key)
    if chain_id != LOCAL_CHAIN:
        raise ChainRefused(f"{ROLE_ENV[role]} must be set for chain {chain_id}")
    Account.enable_unaudited_hdwallet_features()
    return Account.from_mnemonic(HARDHAT_MNEMONIC, account_path=f"m/44'/60'/0'/0/{ROLE_INDEX[role]}")


def transact(w3: Web3, account, fn, **extra):
    tx = fn.build_transaction({"from": account.address, "nonce": w3.eth.get_transaction_count(account.address, "pending"), **extra})
    raw = account.sign_transaction(tx).raw_transaction
    receipt = w3.eth.wait_for_transaction_receipt(w3.eth.send_raw_transaction(raw), timeout=30)
    if receipt.status != 1:
        raise RuntimeError("transaction reverted")
    return receipt


def deploy(w3: Web3, agents=(), cooldowns=(100, 200, 300), cap_bps=2500):
    """Deploy, grant DETECTOR/GOVERNOR roles, register agents. Returns the contract."""
    chain_id = check_chain(w3)
    admin, detector, governor = (account_for(r, chain_id) for r in ("admin", "detector", "governor"))
    abi, bytecode = load_artifact()
    factory = w3.eth.contract(abi=abi, bytecode=bytecode)
    receipt = transact(w3, admin, factory.constructor(admin.address, *cooldowns, cap_bps))
    c = w3.eth.contract(address=receipt.contractAddress, abi=abi)
    transact(w3, admin, c.functions.grantRole(c.functions.DETECTOR_ROLE().call(), detector.address))
    transact(w3, admin, c.functions.grantRole(c.functions.GOVERNOR_ROLE().call(), governor.address))
    for agent in agents:
        transact(w3, governor, c.functions.registerAgent(agent))
    return c
