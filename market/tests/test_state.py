import pytest

from market.state import *  # noqa: F401,F403
from market import state as S

A = "agent_a"
EV = lambda n: bytes([n]) * 32


def mk():
    s = EnforcerState(6, 9, 15, 3000)
    s.register_agent(A)
    return s


def att(s, tier, now, ev=1, nonce=None, deadline=None, **kw):
    return s.attest(A, tier, 5000, s.nonce_of(A) if nonce is None else nonce, EV(ev),
                    now + 100 if deadline is None else deadline, now, **kw)


def test_constructor_validation():
    with pytest.raises(S.ZeroValue):
        EnforcerState(0, 1, 1, 1000)
    with pytest.raises(S.InvalidMaxOrderBps):
        EnforcerState(1, 1, 1, 0)
    with pytest.raises(S.InvalidMaxOrderBps):
        EnforcerState(1, 1, 1, 10000)


def test_registry():
    s = EnforcerState(6, 9, 15, 3000)
    with pytest.raises(S.ZeroAddress):
        s.register_agent(S.ZERO_ADDRESS)
    with pytest.raises(S.Unauthorized):
        s.register_agent(A, by_governor=False)
    s.register_agent(A)
    with pytest.raises(S.AlreadyRegistered):
        s.register_agent(A)
    assert s.is_registered(A) and not s.is_registered("x")
    assert not s.can_trade("x", 0) and s.max_order_bps("x", 0) == 0


def test_escalation_and_cooldowns():
    s = mk()
    assert s.status_of(A, 0) == Status.ACTIVE and s.max_order_bps(A, 0) == 10000
    assert att(s, 1, 10) == 16
    assert s.status_of(A, 10) == Status.FLAGGED and s.max_order_bps(A, 10) == 10000
    assert att(s, 2, 11, ev=2) == 20
    assert s.max_order_bps(A, 11) == 3000 and s.can_trade(A, 11)
    assert att(s, 3, 12, ev=3) == 27
    assert s.max_order_bps(A, 12) == 0 and not s.can_trade(A, 12)
    assert s.nonce_of(A) == 3 and s.expiry_of(A) == 27


def test_invalid_inputs_and_check_order():
    s = mk()
    with pytest.raises(S.NotRegistered):
        s.attest("zz", 1, 1, 0, EV(1), 9, 0)
    for t in (0, 4):
        with pytest.raises(S.InvalidTier):
            att(s, t, 0)
    with pytest.raises(S.InvalidScore):
        s.attest(A, 1, 10001, 0, EV(1), 9, 0)
    s.attest(A, 1, 10000, 0, EV(1), 9, 0)  # boundary ok
    s2 = mk()
    with pytest.raises(S.ZeroEvidence):
        s2.attest(A, 1, 1, 0, S.ZERO_BYTES32, 9, 0)
    with pytest.raises(S.BadSigner):
        att(s2, 1, 0, signer_is_detector=False)


def test_deadline_boundary():
    s = mk()
    with pytest.raises(S.SignatureExpired):
        att(s, 1, 10, deadline=9)
    att(s, 1, 10, deadline=10)  # now == deadline is allowed


def test_nonce_checks_and_bump_on_attest():
    s = mk()
    with pytest.raises(S.BadNonce):
        att(s, 1, 0, nonce=1)
    att(s, 1, 0)
    with pytest.raises(S.BadNonce):
        att(s, 2, 1, ev=2, nonce=0)  # stale nonce
    att(s, 2, 1, ev=2, nonce=1)


def test_evidence_single_use_even_after_lapse():
    s = mk()
    att(s, 1, 0, ev=7)
    with pytest.raises(S.EvidenceAlreadyUsed):
        att(s, 2, 1, ev=7)
    s.lift(A, 2)
    with pytest.raises(S.EvidenceAlreadyUsed):
        att(s, 1, 3, ev=7)  # still used after lift
    att(s, 1, 3, ev=8)
    s2 = mk()
    s2.register_agent("b")
    att(s2, 1, 0, ev=7)
    s2.attest("b", 1, 1, 0, EV(7), 9, 0)  # evidence is per agent


def test_must_escalate_and_freeze_needs_throttle():
    s = mk()
    with pytest.raises(S.FreezeRequiresThrottle):
        att(s, 3, 0)
    att(s, 1, 0)
    with pytest.raises(S.FreezeRequiresThrottle):
        att(s, 3, 1, ev=2)  # flagged is not enough
    with pytest.raises(S.NotAnEscalation):
        att(s, 1, 1, ev=3)
    att(s, 2, 1, ev=4)
    with pytest.raises(S.NotAnEscalation):
        att(s, 2, 2, ev=5)
    att(s, 3, 2, ev=6)
    with pytest.raises(S.NotAnEscalation):
        att(s, 2, 3, ev=9)
    with pytest.raises(S.NotAnEscalation):
        att(s, 3, 3, ev=10)


def test_expiry_boundary_lazy_at_ge():
    s = mk()
    att(s, 2, 10)  # expiry 19
    assert s.expiry_of(A) == 19
    assert s.status_of(A, 18) == Status.THROTTLED
    assert s.status_of(A, 19) == Status.ACTIVE  # >= expiry reads Active
    assert s.max_order_bps(A, 19) == 10000 and s.can_trade(A, 19)
    # after lapse a freeze needs a fresh throttle, and a flag is an escalation again
    with pytest.raises(S.FreezeRequiresThrottle):
        att(s, 3, 19, ev=2)
    att(s, 1, 19, ev=3)


def test_attest_at_exact_expiry_counts_as_active():
    s = mk()
    att(s, 3 - 1, 0)  # throttled until 9
    att(s, 1, 9, ev=2)  # at t=9 lapsed: flag is allowed (would be NotAnEscalation at t=8)
    s2 = mk()
    att(s2, 2, 0)
    with pytest.raises(S.NotAnEscalation):
        att(s2, 1, 8, ev=2)


def test_lapse_stored_status_not_cleared_nonce_unchanged():
    s = mk()
    att(s, 1, 0)
    assert s.status_of(A, 100) == Status.ACTIVE and s.nonce_of(A) == 1 and s.expiry_of(A) == 6


def test_lift_clears_and_bumps_nonce():
    s = mk()
    att(s, 2, 0)
    s.lift(A, 1)
    assert s.status_of(A, 1) == Status.ACTIVE and s.expiry_of(A) == 0 and s.nonce_of(A) == 2
    with pytest.raises(S.BadNonce):
        att(s, 1, 2, ev=2, nonce=1)  # signature issued before the lift is void
    with pytest.raises(S.NotPenalised):
        s.lift(A, 2)
    with pytest.raises(S.NotPenalised):
        s.lift(A, 100)  # lapsed counts as not penalised
    with pytest.raises(S.Unauthorized):
        s.lift(A, 2, by_governor=False)
    with pytest.raises(S.NotRegistered):
        s.lift("zz", 0)


def test_appeal_flow():
    s = mk()
    with pytest.raises(S.NotPenalised):
        s.appeal(A, 0)
    att(s, 2, 0)
    s.appeal(A, 1)
    assert s.appeal_of(A) == Appeal.OPEN
    with pytest.raises(S.AppealAlreadyFiled):
        s.appeal(A, 2)
    s.resolve_appeal(A, False, 3)  # rejected: stays penalised, appeal Resolved, no second appeal
    assert s.status_of(A, 3) == Status.THROTTLED and s.appeal_of(A) == Appeal.RESOLVED
    with pytest.raises(S.AppealAlreadyFiled):
        s.appeal(A, 4)
    with pytest.raises(S.NoOpenAppeal):
        s.resolve_appeal(A, True, 4)


def test_appeal_upheld_clears_and_bumps_nonce():
    s = mk()
    att(s, 2, 0)
    s.appeal(A, 1)
    n = s.nonce_of(A)
    s.resolve_appeal(A, True, 2)
    assert s.status_of(A, 2) == Status.ACTIVE and s.nonce_of(A) == n + 1 and s.appeal_of(A) == Appeal.NONE


def test_new_penalty_closes_open_appeal_and_stale_appeal():
    s = mk()
    att(s, 1, 0)
    s.appeal(A, 1)
    att(s, 2, 2, ev=2)
    assert s.appeal_of(A) == Appeal.NONE
    with pytest.raises(S.NoOpenAppeal):
        s.resolve_appeal(A, True, 3)
    s.appeal(A, 3)
    with pytest.raises(S.NoOpenAppeal):
        s.resolve_appeal(A, True, 11)  # penalty lapsed at 11 (2+9): stale
    with pytest.raises(S.Unauthorized):
        s.resolve_appeal(A, True, 4, by_governor=False)
