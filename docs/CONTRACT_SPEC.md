# Enforcement contract (Phase 4, contract only; no bridge, no Sepolia)
contracts/contracts/CollusionEnforcer.sol, Solidity 0.8.28, OpenZeppelin AccessControl + EIP712/ECDSA. Remove Smoke.sol and its test.
Roles: DEFAULT_ADMIN_ROLE (owner; admin of both others), DETECTOR_ROLE (signs attestations), GOVERNOR_ROLE (appeals).
Status enum: Active, Flagged, Throttled, Frozen. Registry: GOVERNOR registers agents; unregistered agents revert.
attest(Attestation a, bytes sig): anyone may relay; signer recovered by EIP-712 must hold DETECTOR_ROLE.
 Attestation {address agent; uint8 tier(1..3); uint16 scoreBps(<=10000); uint256 nonce; bytes32 evidenceHash; uint64 deadline}.
 nonce must equal the agent's current nonce then increment; expired deadline reverts; evidenceHash nonzero and single-use PER AGENT
 (one group detection penalises several agents with the same evidence). Chain id and contract address bound by the domain.
 Only escalation via attest (tier must exceed the effective status). Freeze requires the agent be already Throttled (no jump to Frozen).
Cooldowns, constructor-set and nonzero: Flag, Throttle, Freeze. statusOf(agent) is a view returning the effective status: after expiry -> Active.
 Document this choice. canTrade(agent): registered and effective status != Frozen. maxOrderBps(agent): Active/Flagged 10000, Throttled constructor value (1..9999), Frozen or unregistered 0.
Appeals: agent (msg.sender) calls appeal(bytes32 reasonHash) when not effectively Active, one open appeal per penalty; GOVERNOR resolves
 resolveAppeal(agent, bool upheld): upheld => Active immediately. GOVERNOR can also lift(agent, reasonHash). A penalty change or lift closes any open appeal; resolving a stale appeal reverts.
Custom errors. Events for everything, carrying evidenceHash, score, tier, nonce, expiry. Pack storage.
Tests: every rule above incl. access control, forged/wrong-domain signature, replay, skipped nonce, expired, evidence reuse (same agent rejects, other agent allowed),
 tier transitions, expiry boundaries, post-expiry re-penalty, appeal lifecycle, role revocation, events. Gas reporter output to a git-ignored file, quiet by default.

Added in review: lift and an upheld appeal increment the agent nonce, voiding signatures issued earlier.
Limits: a single detector key can throttle then freeze (freeze corroboration is bridge policy, not enforced on-chain); a tier cannot be renewed while active.
