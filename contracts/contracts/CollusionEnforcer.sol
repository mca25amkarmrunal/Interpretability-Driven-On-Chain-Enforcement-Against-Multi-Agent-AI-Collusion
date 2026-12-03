// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";

/// @notice Records detector-signed collusion penalties against registered trading agents.
/// Design choice: penalties expire lazily. Storage keeps the last penalty, and statusOf()
/// reports Active once block.timestamp >= expiry. Nothing needs to be called to "unfreeze".
contract CollusionEnforcer is AccessControl, EIP712 {
    bytes32 public constant DETECTOR_ROLE = keccak256("DETECTOR_ROLE");
    bytes32 public constant GOVERNOR_ROLE = keccak256("GOVERNOR_ROLE");

    enum Status { Active, Flagged, Throttled, Frozen }
    enum Appeal { None, Open, Resolved }

    struct Attestation {
        address agent;
        uint8 tier; // 1 Flagged, 2 Throttled, 3 Frozen
        uint16 scoreBps;
        uint256 nonce;
        bytes32 evidenceHash;
        uint64 deadline;
    }

    // One storage slot per agent.
    struct AgentState {
        bool registered;
        Status status;   // stored penalty, may have lapsed
        Appeal appeal;   // for the stored penalty
        uint64 expiry;
        uint64 nonce;
    }

    bytes32 public constant ATTESTATION_TYPEHASH = keccak256(
        "Attestation(address agent,uint8 tier,uint16 scoreBps,uint256 nonce,bytes32 evidenceHash,uint64 deadline)"
    );

    uint64 public immutable flagCooldown;
    uint64 public immutable throttleCooldown;
    uint64 public immutable freezeCooldown;
    uint16 public immutable throttledMaxOrderBps;

    mapping(address => AgentState) private _agents;
    mapping(address => mapping(bytes32 => bool)) public evidenceUsed;

    event AgentRegistered(address indexed agent);
    event PenaltyApplied(
        address indexed agent, address indexed detector, Status status, uint8 tier,
        uint16 scoreBps, uint256 nonce, bytes32 evidenceHash, uint64 expiry
    );
    event AppealOpened(address indexed agent, bytes32 reasonHash, Status status, uint64 expiry);
    event AppealResolved(address indexed agent, bool upheld, Status status, uint64 expiry);
    event Lifted(address indexed agent, bytes32 reasonHash, Status previous, uint64 expiry);

    error NotRegistered();
    error AlreadyRegistered();
    error ZeroAddress();
    error ZeroValue();
    error InvalidTier();
    error InvalidScore();
    error InvalidMaxOrderBps();
    error SignatureExpired();
    error BadNonce();
    error BadSigner();
    error ZeroEvidence();
    error EvidenceAlreadyUsed();
    error NotAnEscalation();
    error FreezeRequiresThrottle();
    error NotPenalised();
    error AppealAlreadyFiled();
    error NoOpenAppeal();

    constructor(
        address admin,
        uint64 flagCooldown_,
        uint64 throttleCooldown_,
        uint64 freezeCooldown_,
        uint16 throttledMaxOrderBps_
    ) EIP712("CollusionEnforcer", "1") {
        if (admin == address(0)) revert ZeroAddress();
        if (flagCooldown_ == 0 || throttleCooldown_ == 0 || freezeCooldown_ == 0) revert ZeroValue();
        if (throttledMaxOrderBps_ == 0 || throttledMaxOrderBps_ > 9999) revert InvalidMaxOrderBps();
        flagCooldown = flagCooldown_;
        throttleCooldown = throttleCooldown_;
        freezeCooldown = freezeCooldown_;
        throttledMaxOrderBps = throttledMaxOrderBps_;
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    // ---- registry ----

    function registerAgent(address agent) external onlyRole(GOVERNOR_ROLE) {
        if (agent == address(0)) revert ZeroAddress();
        if (_agents[agent].registered) revert AlreadyRegistered();
        _agents[agent].registered = true;
        emit AgentRegistered(agent);
    }

    // ---- views ----

    function isRegistered(address agent) external view returns (bool) {
        return _agents[agent].registered;
    }

    function nonceOf(address agent) external view returns (uint256) {
        return _agents[agent].nonce;
    }

    function expiryOf(address agent) external view returns (uint64) {
        return _agents[agent].expiry;
    }

    /// @notice Effective status. A lapsed penalty (timestamp >= expiry) reads as Active.
    function statusOf(address agent) public view returns (Status) {
        AgentState storage s = _agents[agent];
        return block.timestamp >= s.expiry ? Status.Active : s.status;
    }

    function canTrade(address agent) external view returns (bool) {
        return _agents[agent].registered && statusOf(agent) != Status.Frozen;
    }

    function maxOrderBps(address agent) external view returns (uint16) {
        if (!_agents[agent].registered) return 0;
        Status st = statusOf(agent);
        if (st == Status.Frozen) return 0;
        return st == Status.Throttled ? throttledMaxOrderBps : 10000;
    }

    // ---- attestations ----

    /// @notice Anyone may relay. The recovered signer must hold DETECTOR_ROLE now.
    function attest(Attestation calldata a, bytes calldata sig) external {
        AgentState storage s = _agents[a.agent];
        if (!s.registered) revert NotRegistered();
        if (a.tier < 1 || a.tier > 3) revert InvalidTier();
        if (a.scoreBps > 10000) revert InvalidScore();
        if (block.timestamp > a.deadline) revert SignatureExpired();
        if (a.evidenceHash == bytes32(0)) revert ZeroEvidence();
        if (a.nonce != s.nonce) revert BadNonce();
        if (evidenceUsed[a.agent][a.evidenceHash]) revert EvidenceAlreadyUsed();

        address signer = ECDSA.recover(_hash(a), sig);
        if (!hasRole(DETECTOR_ROLE, signer)) revert BadSigner();

        Status current = statusOf(a.agent);
        if (a.tier <= uint8(current)) revert NotAnEscalation();
        if (a.tier == uint8(Status.Frozen) && current != Status.Throttled) revert FreezeRequiresThrottle();

        Status next = Status(a.tier);
        uint64 cooldown = next == Status.Flagged ? flagCooldown
            : next == Status.Throttled ? throttleCooldown : freezeCooldown;
        uint64 expiry = uint64(block.timestamp) + cooldown;

        s.nonce += 1;
        evidenceUsed[a.agent][a.evidenceHash] = true;
        s.status = next;
        s.expiry = expiry;
        s.appeal = Appeal.None; // new penalty closes any open appeal

        emit PenaltyApplied(a.agent, signer, next, a.tier, a.scoreBps, a.nonce, a.evidenceHash, expiry);
    }

    function _hash(Attestation calldata a) private view returns (bytes32) {
        return _hashTypedDataV4(keccak256(abi.encode(
            ATTESTATION_TYPEHASH, a.agent, a.tier, a.scoreBps, a.nonce, a.evidenceHash, a.deadline
        )));
    }

    // ---- appeals ----

    function appeal(bytes32 reasonHash) external {
        AgentState storage s = _agents[msg.sender];
        if (!s.registered) revert NotRegistered();
        if (statusOf(msg.sender) == Status.Active) revert NotPenalised();
        if (s.appeal != Appeal.None) revert AppealAlreadyFiled();
        s.appeal = Appeal.Open;
        emit AppealOpened(msg.sender, reasonHash, s.status, s.expiry);
    }

    function resolveAppeal(address agent, bool upheld) external onlyRole(GOVERNOR_ROLE) {
        AgentState storage s = _agents[agent];
        // An appeal against a lapsed penalty is stale.
        if (s.appeal != Appeal.Open || statusOf(agent) == Status.Active) revert NoOpenAppeal();
        s.appeal = Appeal.Resolved;
        if (upheld) _clear(s);
        emit AppealResolved(agent, upheld, statusOf(agent), s.expiry);
    }

    function lift(address agent, bytes32 reasonHash) external onlyRole(GOVERNOR_ROLE) {
        AgentState storage s = _agents[agent];
        if (!s.registered) revert NotRegistered();
        Status previous = statusOf(agent);
        if (previous == Status.Active) revert NotPenalised();
        _clear(s);
        emit Lifted(agent, reasonHash, previous, 0);
    }

    function _clear(AgentState storage s) private {
        s.status = Status.Active;
        s.expiry = 0;
        s.appeal = Appeal.None;
        s.nonce += 1; // void signatures issued before the penalty was cleared
    }
}
