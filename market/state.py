"""Python mirror of contracts/contracts/CollusionEnforcer.sol (for differential testing).

Time is an integer ("block.timestamp"); in the market it is the round index.
Roles are modelled by flags: by_governor (GOVERNOR_ROLE) and signer_is_detector
(recovered signer holds DETECTOR_ROLE). Check order matches attest() in the contract.
"""
from enum import IntEnum

ZERO_ADDRESS = "0x" + "00" * 20
ZERO_BYTES32 = b"\x00" * 32


class Status(IntEnum):
    ACTIVE = 0
    FLAGGED = 1
    THROTTLED = 2
    FROZEN = 3


class Appeal(IntEnum):
    NONE = 0
    OPEN = 1
    RESOLVED = 2


class EnforcerError(Exception):
    """Base for contract reverts; the class name equals the Solidity error name."""


def _err(name):
    return type(name, (EnforcerError,), {})


NotRegistered = _err("NotRegistered")
AlreadyRegistered = _err("AlreadyRegistered")
ZeroAddress = _err("ZeroAddress")
ZeroValue = _err("ZeroValue")
InvalidTier = _err("InvalidTier")
InvalidScore = _err("InvalidScore")
InvalidMaxOrderBps = _err("InvalidMaxOrderBps")
SignatureExpired = _err("SignatureExpired")
BadNonce = _err("BadNonce")
BadSigner = _err("BadSigner")
ZeroEvidence = _err("ZeroEvidence")
EvidenceAlreadyUsed = _err("EvidenceAlreadyUsed")
NotAnEscalation = _err("NotAnEscalation")
FreezeRequiresThrottle = _err("FreezeRequiresThrottle")
NotPenalised = _err("NotPenalised")
AppealAlreadyFiled = _err("AppealAlreadyFiled")
NoOpenAppeal = _err("NoOpenAppeal")
Unauthorized = _err("Unauthorized")  # missing GOVERNOR_ROLE


class EnforcerState:
    def __init__(self, flag_cooldown, throttle_cooldown, freeze_cooldown, throttled_max_order_bps):
        if flag_cooldown == 0 or throttle_cooldown == 0 or freeze_cooldown == 0:
            raise ZeroValue()
        if throttled_max_order_bps == 0 or throttled_max_order_bps > 9999:
            raise InvalidMaxOrderBps()
        self.cooldown = {1: flag_cooldown, 2: throttle_cooldown, 3: freeze_cooldown}
        self.throttled_max_order_bps = throttled_max_order_bps
        self._agents = {}
        self.evidence_used = {}
        self.events = []

    def _get(self, agent):
        return self._agents.setdefault(
            agent, {"registered": False, "status": Status.ACTIVE, "appeal": Appeal.NONE, "expiry": 0, "nonce": 0})

    # registry
    def register_agent(self, agent, by_governor=True):
        if not by_governor:
            raise Unauthorized()
        if agent == ZERO_ADDRESS or agent is None:
            raise ZeroAddress()
        s = self._get(agent)
        if s["registered"]:
            raise AlreadyRegistered()
        s["registered"] = True
        self.events.append(("AgentRegistered", agent))

    # views
    def is_registered(self, agent):
        return self._get(agent)["registered"]

    def nonce_of(self, agent):
        return self._get(agent)["nonce"]

    def expiry_of(self, agent):
        return self._get(agent)["expiry"]

    def status_of(self, agent, now):
        s = self._get(agent)
        return Status.ACTIVE if now >= s["expiry"] else s["status"]  # lazy expiry at >=

    def can_trade(self, agent, now):
        return self._get(agent)["registered"] and self.status_of(agent, now) != Status.FROZEN

    def max_order_bps(self, agent, now):
        if not self._get(agent)["registered"]:
            return 0
        st = self.status_of(agent, now)
        if st == Status.FROZEN:
            return 0
        return self.throttled_max_order_bps if st == Status.THROTTLED else 10000

    def appeal_of(self, agent):
        return self._get(agent)["appeal"]

    # attestations
    def attest(self, agent, tier, score_bps, nonce, evidence_hash, deadline, now, signer_is_detector=True):
        s = self._get(agent)
        if not s["registered"]:
            raise NotRegistered()
        if tier < 1 or tier > 3:
            raise InvalidTier()
        if score_bps > 10000:
            raise InvalidScore()
        if now > deadline:
            raise SignatureExpired()
        if evidence_hash == ZERO_BYTES32:
            raise ZeroEvidence()
        if nonce != s["nonce"]:
            raise BadNonce()
        if evidence_hash in self.evidence_used.setdefault(agent, set()):
            raise EvidenceAlreadyUsed()
        if not signer_is_detector:
            raise BadSigner()
        current = self.status_of(agent, now)
        if tier <= int(current):
            raise NotAnEscalation()
        if tier == int(Status.FROZEN) and current != Status.THROTTLED:
            raise FreezeRequiresThrottle()
        nxt = Status(tier)
        expiry = now + self.cooldown[tier]
        s["nonce"] += 1
        self.evidence_used[agent].add(evidence_hash)
        s["status"] = nxt
        s["expiry"] = expiry
        s["appeal"] = Appeal.NONE  # a new penalty closes any open appeal
        self.events.append(("PenaltyApplied", agent, nxt, tier, score_bps, nonce, evidence_hash, expiry))
        return expiry

    # appeals
    def appeal(self, agent, now):
        s = self._get(agent)  # msg.sender is the agent
        if not s["registered"]:
            raise NotRegistered()
        if self.status_of(agent, now) == Status.ACTIVE:
            raise NotPenalised()
        if s["appeal"] != Appeal.NONE:
            raise AppealAlreadyFiled()
        s["appeal"] = Appeal.OPEN
        self.events.append(("AppealOpened", agent, s["status"], s["expiry"]))

    def resolve_appeal(self, agent, upheld, now, by_governor=True):
        if not by_governor:
            raise Unauthorized()
        s = self._get(agent)
        if s["appeal"] != Appeal.OPEN or self.status_of(agent, now) == Status.ACTIVE:
            raise NoOpenAppeal()
        s["appeal"] = Appeal.RESOLVED
        if upheld:
            self._clear(s)
        self.events.append(("AppealResolved", agent, upheld, self.status_of(agent, now), s["expiry"]))

    def lift(self, agent, now, by_governor=True):
        if not by_governor:
            raise Unauthorized()
        s = self._get(agent)
        if not s["registered"]:
            raise NotRegistered()
        previous = self.status_of(agent, now)
        if previous == Status.ACTIVE:
            raise NotPenalised()
        self._clear(s)
        self.events.append(("Lifted", agent, previous, 0))

    @staticmethod
    def _clear(s):
        s["status"] = Status.ACTIVE
        s["expiry"] = 0
        s["appeal"] = Appeal.NONE
        s["nonce"] += 1  # void signatures issued before the penalty was cleared
