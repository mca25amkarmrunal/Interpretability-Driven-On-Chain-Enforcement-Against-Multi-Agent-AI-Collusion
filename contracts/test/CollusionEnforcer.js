const { expect } = require("chai");
const { ethers } = require("hardhat");
const { time, loadFixture } = require("@nomicfoundation/hardhat-toolbox/network-helpers");

const FLAG = 100, THROTTLE = 200, FREEZE = 300, CAP = 2500;
const S = { Active: 0, Flagged: 1, Throttled: 2, Frozen: 3 };
const TYPES = {
  Attestation: [
    { name: "agent", type: "address" }, { name: "tier", type: "uint8" },
    { name: "scoreBps", type: "uint16" }, { name: "nonce", type: "uint256" },
    { name: "evidenceHash", type: "bytes32" }, { name: "deadline", type: "uint64" },
  ],
};
const ev = (n) => ethers.id("evidence" + n);

async function deploy() {
  const [admin, detector, governor, agent, agent2, stranger] = await ethers.getSigners();
  const c = await ethers.deployContract("CollusionEnforcer", [admin.address, FLAG, THROTTLE, FREEZE, CAP]);
  await c.connect(admin).grantRole(await c.DETECTOR_ROLE(), detector.address);
  await c.connect(admin).grantRole(await c.GOVERNOR_ROLE(), governor.address);
  await c.connect(governor).registerAgent(agent.address);
  await c.connect(governor).registerAgent(agent2.address);
  const domain = { name: "CollusionEnforcer", version: "1", chainId: (await ethers.provider.getNetwork()).chainId, verifyingContract: await c.getAddress() };
  const make = async (over = {}) => ({
    agent: agent.address, tier: 1, scoreBps: 9000, nonce: 0, evidenceHash: ev(1),
    deadline: (await time.latest()) + 1000, ...over,
  });
  const sign = (a, signer = detector, d = domain) => signer.signTypedData(d, TYPES, a);
  // build, sign (as detector) and relay
  const send = async (over = {}, signer = detector) => {
    const a = await make(over);
    return c.connect(stranger).attest(a, await sign(a, signer));
  };
  return { c, admin, detector, governor, agent, agent2, stranger, domain, make, sign, send };
}

describe("CollusionEnforcer", () => {
  describe("deployment and roles", () => {
    it("rejects bad constructor args", async () => {
      const [a] = await ethers.getSigners();
      const f = await ethers.getContractFactory("CollusionEnforcer");
      await expect(f.deploy(ethers.ZeroAddress, 1, 1, 1, 5000)).to.be.revertedWithCustomError(f, "ZeroAddress");
      for (const args of [[0, 1, 1, 5000], [1, 0, 1, 5000], [1, 1, 0, 5000]])
        await expect(f.deploy(a.address, ...args)).to.be.revertedWithCustomError(f, "ZeroValue");
      for (const cap of [0, 10000])
        await expect(f.deploy(a.address, 1, 1, 1, cap)).to.be.revertedWithCustomError(f, "InvalidMaxOrderBps");
    });
    it("admin administers both roles, others cannot", async () => {
      const { c, admin, stranger } = await loadFixture(deploy);
      expect(await c.getRoleAdmin(await c.DETECTOR_ROLE())).to.equal(ethers.ZeroHash);
      expect(await c.getRoleAdmin(await c.GOVERNOR_ROLE())).to.equal(ethers.ZeroHash);
      await expect(c.connect(stranger).grantRole(await c.DETECTOR_ROLE(), stranger.address))
        .to.be.revertedWithCustomError(c, "AccessControlUnauthorizedAccount");
      expect(await c.hasRole(ethers.ZeroHash, admin.address)).to.equal(true);
    });
    it("only governor registers, once, non-zero", async () => {
      const { c, governor, stranger, agent } = await loadFixture(deploy);
      await expect(c.connect(stranger).registerAgent(stranger.address)).to.be.revertedWithCustomError(c, "AccessControlUnauthorizedAccount");
      await expect(c.connect(governor).registerAgent(agent.address)).to.be.revertedWithCustomError(c, "AlreadyRegistered");
      await expect(c.connect(governor).registerAgent(ethers.ZeroAddress)).to.be.revertedWithCustomError(c, "ZeroAddress");
      await expect(c.connect(governor).registerAgent(stranger.address)).to.emit(c, "AgentRegistered").withArgs(stranger.address);
    });
    it("unregistered agents revert and have no rights", async () => {
      const { c, stranger, make, sign } = await loadFixture(deploy);
      const a = await make({ agent: stranger.address });
      await expect(c.attest(a, await sign(a))).to.be.revertedWithCustomError(c, "NotRegistered");
      await expect(c.connect(stranger).appeal(ev(1))).to.be.revertedWithCustomError(c, "NotRegistered");
      expect(await c.canTrade(stranger.address)).to.equal(false);
      expect(await c.maxOrderBps(stranger.address)).to.equal(0);
    });
  });

  describe("attest validation", () => {
    it("accepts a valid attestation from any relayer and emits full event", async () => {
      const { c, agent, detector, send } = await loadFixture(deploy);
      const tx = send({ scoreBps: 8000 });
      const exp = (await time.latest()) + 1 + FLAG;
      await expect(tx).to.emit(c, "PenaltyApplied").withArgs(agent.address, detector.address, S.Flagged, 1, 8000, 0, ev(1), exp);
      expect(await c.statusOf(agent.address)).to.equal(S.Flagged);
      expect(await c.nonceOf(agent.address)).to.equal(1);
      expect(await c.expiryOf(agent.address)).to.equal(exp);
    });
    it("rejects forged signature (non-detector signer)", async () => {
      const { c, stranger, send } = await loadFixture(deploy);
      await expect(send({}, stranger)).to.be.revertedWithCustomError(c, "BadSigner");
    });
    it("rejects tampered fields and malformed signature", async () => {
      const { c, make, sign } = await loadFixture(deploy);
      const a = await make();
      const sig = await sign(a);
      await expect(c.attest({ ...a, scoreBps: 1 }, sig)).to.be.revertedWithCustomError(c, "BadSigner");
      await expect(c.attest(a, "0x1234")).to.be.revertedWithCustomError(c, "ECDSAInvalidSignatureLength");
    });
    it("rejects wrong chain id and wrong contract", async () => {
      const { c, domain, make, sign } = await loadFixture(deploy);
      const a = await make();
      await expect(c.attest(a, await sign(a, undefined, { ...domain, chainId: 1 }))).to.be.revertedWithCustomError(c, "BadSigner");
      await expect(c.attest(a, await sign(a, undefined, { ...domain, verifyingContract: ethers.Wallet.createRandom().address })))
        .to.be.revertedWithCustomError(c, "BadSigner");
    });
    it("rejects replay of the same signature", async () => {
      const { c, make, sign } = await loadFixture(deploy);
      const a = await make();
      const sig = await sign(a);
      await c.attest(a, sig);
      await expect(c.attest(a, sig)).to.be.revertedWithCustomError(c, "BadNonce");
    });
    it("rejects skipped and stale nonces", async () => {
      const { c, send } = await loadFixture(deploy);
      await expect(send({ nonce: 1 })).to.be.revertedWithCustomError(c, "BadNonce");
      await send({});
      await expect(send({ nonce: 0, tier: 2, evidenceHash: ev(2) })).to.be.revertedWithCustomError(c, "BadNonce");
      await expect(send({ nonce: 2, tier: 2, evidenceHash: ev(2) })).to.be.revertedWithCustomError(c, "BadNonce");
    });
    it("deadline boundary: equal to now ok, past reverts", async () => {
      const { c, send } = await loadFixture(deploy);
      const now = await time.latest();
      await time.setNextBlockTimestamp(now + 10);
      await send({ deadline: now + 10 }); // block.timestamp == deadline
      await time.setNextBlockTimestamp(now + 20);
      await expect(send({ nonce: 1, tier: 2, evidenceHash: ev(2), deadline: now + 19 })).to.be.revertedWithCustomError(c, "SignatureExpired");
    });
    it("validates tier, score, evidence", async () => {
      const { c, send } = await loadFixture(deploy);
      await expect(send({ tier: 0 })).to.be.revertedWithCustomError(c, "InvalidTier");
      await expect(send({ tier: 4 })).to.be.revertedWithCustomError(c, "InvalidTier");
      await expect(send({ scoreBps: 10001 })).to.be.revertedWithCustomError(c, "InvalidScore");
      await expect(send({ evidenceHash: ethers.ZeroHash })).to.be.revertedWithCustomError(c, "ZeroEvidence");
      await send({ scoreBps: 10000 }); // max allowed
    });
    it("revoked detector's signatures stop working; new detector works", async () => {
      const { c, admin, detector, stranger, make, sign } = await loadFixture(deploy);
      const a = await make();
      const sig = await sign(a);
      await c.connect(admin).revokeRole(await c.DETECTOR_ROLE(), detector.address);
      await expect(c.attest(a, sig)).to.be.revertedWithCustomError(c, "BadSigner");
      await c.connect(admin).grantRole(await c.DETECTOR_ROLE(), stranger.address);
      await c.attest(a, await sign(a, stranger));
    });
    it("revoked governor can no longer register or resolve", async () => {
      const { c, admin, governor, stranger } = await loadFixture(deploy);
      await c.connect(admin).revokeRole(await c.GOVERNOR_ROLE(), governor.address);
      await expect(c.connect(governor).registerAgent(stranger.address)).to.be.revertedWithCustomError(c, "AccessControlUnauthorizedAccount");
      await expect(c.connect(governor).lift(stranger.address, ev(1))).to.be.revertedWithCustomError(c, "AccessControlUnauthorizedAccount");
    });
  });

  describe("evidence reuse", () => {
    it("same agent cannot reuse; another agent can", async () => {
      const { c, agent2, send } = await loadFixture(deploy);
      await send({});
      await expect(send({ nonce: 1, tier: 2 })).to.be.revertedWithCustomError(c, "EvidenceAlreadyUsed");
      await send({ agent: agent2.address });
      expect(await c.evidenceUsed(agent2.address, ev(1))).to.equal(true);
    });
    it("failed attestation does not burn evidence", async () => {
      const { c, send } = await loadFixture(deploy);
      await expect(send({ tier: 3 })).to.be.revertedWithCustomError(c, "FreezeRequiresThrottle");
      await send({ tier: 1 });
    });
  });

  describe("tier transitions", () => {
    it("escalates Flagged -> Throttled -> Frozen with matching limits", async () => {
      const { c, agent, send } = await loadFixture(deploy);
      expect(await c.maxOrderBps(agent.address)).to.equal(10000);
      await send({});
      expect(await c.maxOrderBps(agent.address)).to.equal(10000);
      expect(await c.canTrade(agent.address)).to.equal(true);
      await send({ nonce: 1, tier: 2, evidenceHash: ev(2) });
      expect(await c.statusOf(agent.address)).to.equal(S.Throttled);
      expect(await c.maxOrderBps(agent.address)).to.equal(CAP);
      expect(await c.canTrade(agent.address)).to.equal(true);
      await send({ nonce: 2, tier: 3, evidenceHash: ev(3) });
      expect(await c.statusOf(agent.address)).to.equal(S.Frozen);
      expect(await c.maxOrderBps(agent.address)).to.equal(0);
      expect(await c.canTrade(agent.address)).to.equal(false);
    });
    it("Active -> Throttled directly is allowed", async () => {
      const { c, agent, send } = await loadFixture(deploy);
      await send({ tier: 2 });
      expect(await c.statusOf(agent.address)).to.equal(S.Throttled);
    });
    it("no jump to Frozen from Active or Flagged", async () => {
      const { c, send } = await loadFixture(deploy);
      await expect(send({ tier: 3 })).to.be.revertedWithCustomError(c, "FreezeRequiresThrottle");
      await send({});
      await expect(send({ nonce: 1, tier: 3, evidenceHash: ev(2) })).to.be.revertedWithCustomError(c, "FreezeRequiresThrottle");
    });
    it("no de-escalation or same-tier repeat", async () => {
      const { c, send } = await loadFixture(deploy);
      await send({ tier: 2 });
      await expect(send({ nonce: 1, tier: 1, evidenceHash: ev(2) })).to.be.revertedWithCustomError(c, "NotAnEscalation");
      await expect(send({ nonce: 1, tier: 2, evidenceHash: ev(3) })).to.be.revertedWithCustomError(c, "NotAnEscalation");
    });
    it("nothing beyond Frozen", async () => {
      const { c, send } = await loadFixture(deploy);
      await send({ tier: 2 });
      await send({ nonce: 1, tier: 3, evidenceHash: ev(2) });
      await expect(send({ nonce: 2, tier: 3, evidenceHash: ev(3) })).to.be.revertedWithCustomError(c, "NotAnEscalation");
    });
  });

  describe("expiry", () => {
    it("boundary: active exactly at expiry, penalised one second before", async () => {
      const { c, agent, send } = await loadFixture(deploy);
      await send({});
      const exp = Number(await c.expiryOf(agent.address));
      await time.setNextBlockTimestamp(exp - 1);
      await ethers.provider.send("evm_mine");
      expect(await c.statusOf(agent.address)).to.equal(S.Flagged);
      await time.setNextBlockTimestamp(exp);
      await ethers.provider.send("evm_mine");
      expect(await c.statusOf(agent.address)).to.equal(S.Active);
    });
    it("frozen agent trades again after freeze cooldown", async () => {
      const { c, agent, send } = await loadFixture(deploy);
      await send({ tier: 2 });
      await send({ nonce: 1, tier: 3, evidenceHash: ev(2) });
      await time.increase(FREEZE);
      expect(await c.canTrade(agent.address)).to.equal(true);
      expect(await c.maxOrderBps(agent.address)).to.equal(10000);
    });
    it("post-expiry re-penalty: Flagged again, and Frozen needs a fresh Throttle", async () => {
      const { c, agent, send } = await loadFixture(deploy);
      await send({ tier: 2 });
      await time.increase(THROTTLE);
      expect(await c.statusOf(agent.address)).to.equal(S.Active);
      await send({ nonce: 1, tier: 1, evidenceHash: ev(2) }); // lower tier fine since effectively Active
      expect(await c.statusOf(agent.address)).to.equal(S.Flagged);
      await time.increase(FLAG);
      await expect(send({ nonce: 2, tier: 3, evidenceHash: ev(3) })).to.be.revertedWithCustomError(c, "FreezeRequiresThrottle");
    });
    it("escalation resets expiry to the new cooldown", async () => {
      const { c, agent, send } = await loadFixture(deploy);
      await send({});
      await time.increase(FLAG - 10);
      await send({ nonce: 1, tier: 2, evidenceHash: ev(2) });
      expect(await c.expiryOf(agent.address)).to.equal((await time.latest()) + THROTTLE);
    });
  });

  describe("appeals", () => {
    it("lifecycle: appeal, upheld => Active immediately", async () => {
      const { c, agent, governor, send } = await loadFixture(deploy);
      await send({ tier: 2 });
      await expect(c.connect(agent).appeal(ev(9))).to.emit(c, "AppealOpened")
        .withArgs(agent.address, ev(9), S.Throttled, await c.expiryOf(agent.address));
      await expect(c.connect(governor).resolveAppeal(agent.address, true)).to.emit(c, "AppealResolved")
        .withArgs(agent.address, true, S.Active, 0);
      expect(await c.statusOf(agent.address)).to.equal(S.Active);
      expect(await c.maxOrderBps(agent.address)).to.equal(10000);
    });
    it("rejected appeal keeps penalty and cannot be refiled", async () => {
      const { c, agent, governor, send } = await loadFixture(deploy);
      await send({});
      await c.connect(agent).appeal(ev(9));
      await c.connect(governor).resolveAppeal(agent.address, false);
      expect(await c.statusOf(agent.address)).to.equal(S.Flagged);
      await expect(c.connect(agent).appeal(ev(9))).to.be.revertedWithCustomError(c, "AppealAlreadyFiled");
      await expect(c.connect(governor).resolveAppeal(agent.address, true)).to.be.revertedWithCustomError(c, "NoOpenAppeal");
    });
    it("one open appeal per penalty; a new penalty allows a new appeal", async () => {
      const { c, agent, send } = await loadFixture(deploy);
      await send({});
      await c.connect(agent).appeal(ev(9));
      await expect(c.connect(agent).appeal(ev(9))).to.be.revertedWithCustomError(c, "AppealAlreadyFiled");
      await send({ nonce: 1, tier: 2, evidenceHash: ev(2) });
      await c.connect(agent).appeal(ev(8));
    });
    it("cannot appeal when Active or after expiry", async () => {
      const { c, agent, send } = await loadFixture(deploy);
      await expect(c.connect(agent).appeal(ev(9))).to.be.revertedWithCustomError(c, "NotPenalised");
      await send({});
      await time.increase(FLAG);
      await expect(c.connect(agent).appeal(ev(9))).to.be.revertedWithCustomError(c, "NotPenalised");
    });
    it("new penalty closes the open appeal; resolving it reverts", async () => {
      const { c, agent, governor, send } = await loadFixture(deploy);
      await send({});
      await c.connect(agent).appeal(ev(9));
      await send({ nonce: 1, tier: 2, evidenceHash: ev(2) });
      await expect(c.connect(governor).resolveAppeal(agent.address, true)).to.be.revertedWithCustomError(c, "NoOpenAppeal");
    });
    it("appeal that lapses with its penalty is stale", async () => {
      const { c, agent, governor, send } = await loadFixture(deploy);
      await send({});
      await c.connect(agent).appeal(ev(9));
      await time.increase(FLAG);
      await expect(c.connect(governor).resolveAppeal(agent.address, true)).to.be.revertedWithCustomError(c, "NoOpenAppeal");
    });
    it("lift clears penalty and closes appeal", async () => {
      const { c, agent, governor, send } = await loadFixture(deploy);
      await send({ tier: 2 });
      await c.connect(agent).appeal(ev(9));
      await expect(c.connect(governor).lift(agent.address, ev(7))).to.emit(c, "Lifted").withArgs(agent.address, ev(7), S.Throttled, 0);
      expect(await c.statusOf(agent.address)).to.equal(S.Active);
      await expect(c.connect(governor).resolveAppeal(agent.address, true)).to.be.revertedWithCustomError(c, "NoOpenAppeal");
      await expect(c.connect(governor).lift(agent.address, ev(7))).to.be.revertedWithCustomError(c, "NotPenalised");
    });
    it("lift then re-penalty restarts from Active (nonce keeps counting)", async () => {
      const { c, agent, governor, send } = await loadFixture(deploy);
      await send({ tier: 2 });
      await c.connect(governor).lift(agent.address, ev(7));
      await send({ nonce: 2, tier: 1, evidenceHash: ev(2) });
      expect(await c.statusOf(agent.address)).to.equal(S.Flagged);
    });
    it("clearing a penalty voids signatures issued before it", async () => {
      for (const how of ["lift", "appeal"]) {
        const { c, agent, governor, stranger, make, sign, send } = await loadFixture(deploy);
        await send({ tier: 2 });
        const pending = await make({ nonce: 1, tier: 3, evidenceHash: ev(2) });
        const low = await make({ nonce: 1, tier: 2, evidenceHash: ev(3) });
        const [s1, s2] = [await sign(pending), await sign(low)];
        if (how === "lift") await c.connect(governor).lift(agent.address, ev(7));
        else {
          await c.connect(agent).appeal(ev(9));
          await c.connect(governor).resolveAppeal(agent.address, true);
        }
        await expect(c.connect(stranger).attest(pending, s1)).to.be.revertedWithCustomError(c, "BadNonce");
        await expect(c.connect(stranger).attest(low, s2)).to.be.revertedWithCustomError(c, "BadNonce");
        expect(await c.statusOf(agent.address)).to.equal(S.Active);
      }
    });
    it("access control on resolve and lift; lift needs registered agent", async () => {
      const { c, agent, stranger, send } = await loadFixture(deploy);
      await send({});
      await expect(c.connect(agent).resolveAppeal(agent.address, true)).to.be.revertedWithCustomError(c, "AccessControlUnauthorizedAccount");
      await expect(c.connect(stranger).lift(agent.address, ev(1))).to.be.revertedWithCustomError(c, "AccessControlUnauthorizedAccount");
    });
  });
});
