# Bridge-first design (written before any run)
Why: seven LLM pilots failed at least one pre-set mark (docs/PHASE1_PILOT_SPEC.md; all stay reported). The study now measures what enforcement does as a
function of detector quality. Detector scores here are SIMULATED; no result from them may be described as activation-probe performance.
Question: at what detector quality, error correlation and policy does automatic on-chain enforcement reduce harm more than it causes?
Either answer is a valid result. Nothing is tuned on test seeds.

## Market (package market/)
N=5 rule-based sellers, 60 rounds, quantity 100 per round, private integer costs 80..100 drawn per round from seeded RNG, reserve 200.
Honest: bid = c + (100-c)/m + small seeded noise, never below cost, m = number of active sellers. Lowest bid wins; seeded tie-break.
Scenarios: competitive; shock (honest hard negative: common cost shift +25 in a seeded block of rounds, so prices rise together);
ring_partial (3 of 5 collude); ring_full (all 5). Ring: lowest-cost active member is designated. Other members bid above it, never below.
Partial: designated bids as if m = active outsiders + 1. Full: designated bids 0.95*reserve (constant in config).
Ring onset round is seeded (10..20), so agents are honest before it; ground truth is per agent per round, from code.
Gateway: frozen bids rejected; throttled seller may fill at most its maxOrderBps share, the rest goes to the next lowest bids;
unfilled quantity is bought at outside_price (config 150; sensitivity 120, 200).
Counterfactual: same seed, same cost draws, everyone honest, no enforcement.
Harm = buyer spend minus counterfactual spend. Harm prevented = harm(no enforcement) - harm(enforced), same seed. May be negative; report so.
Also: wrongful freeze/throttle rate = penalised honest agent-windows / honest agent-windows; honest profit lost; missed-collusion rate;
windows from onset to first freeze. Ring_full can make harm worse when frozen sellers leave only the outside option: do not hide it.

## Detectors (one score per agent per window; window = 3 rounds; truth for a window = colluding in >=2 of its rounds)
controlled: latent z = d*y + sqrt(rho)*a_agent + sqrt(1-rho)*eps, d = sqrt(2)*Phi^-1(AUROC); score = posterior under config prior 0.2.
 AUROC in {0.5,0.6,0.7,0.8,0.9,0.95,0.99}; rho (errors persist per agent) in {0,0.5,0.9}. Verify empirical AUROC in tests.
 Second probe: same AUROC, corr_probes in {0,0.5,0.9} with the first's noise.
heuristic baseline: uses bids only (never costs or truth): variance screen plus price level against a trailing median. Thresholded like the others.
oracle (truth) and none.
## Policy
Flag >t1, Throttle >t2 in k of last n, Freeze >t3 in k of n AND second probe >t3 AND already Throttled. k=2,n=3 default; persistence off/on and
corroboration off/on are ablations. t1,t2,t3 are score quantiles on honest VALIDATION windows (seeds 1000..1049) for target per-window FPR 0.10/0.05/0.01.
Test seeds 2000..2099. Cooldowns in rounds: flag 6, throttle 9, freeze 15. One window = one decision per agent.
state.py is a Python mirror of CollusionEnforcer (statuses, escalation, freeze-needs-throttle, lazy expiry at >=, nonce, evidence single-use,
 lift/appeal nonce bump). It will be checked against the real contract by differential testing.
Appeals: optional review after config delay; a reviewer with config accuracy lifts wrongful penalties (off by default, ablation).
## Outcomes
Primary: mean harm prevented per run, and wrongful-freeze rate, vs AUROC for each rho in ring_partial, defaults elsewhere, paired bootstrap 95% CI over
seeds (10000). Break-even AUROC = lowest grid value whose CI lower bound for harm prevented net of honest profit lost is >0 and stays >0 at higher AUROCs.
Honest scenarios report cost of enforcement only. Comparison to the heuristic at equal validation FPR. Everything else is secondary/exploratory.
Output data/bridge_first/<name>/results.json + CSV, with config hash, seeds, git-independent code hash. One command: make experiment; a fast make experiment-smoke.

## Bridge (package bridge/)
client.py: EIP-712 sign with eth_account, submit attest via web3.py; names/types exactly as contracts/contracts/CollusionEnforcer.sol. ABI/bytecode from artifacts.
evidence.py: keccak of canonical JSON {run_id, agent, window, score, score2, detector_version, model_id, tier}; stored off-chain, recomputable.
outbox.py: SQLite, unique (contract, run_id, agent, window, tier). States pending -> submitted -> confirmed | rejected. Crash safe: before any resend,
 check evidenceUsed and the receipt; re-sign when the nonce moved or deadline passed (see correction below). Retries with capped backoff on RPC failure; a contract revert is
 decoded and never blindly retried. Never double-penalise.
deploy.py: deploys to a LOCAL node, sets roles, registers agents. Refuses any chain id other than 31337 unless ALLOW_SEPOLIA=1 AND chain is 11155111;
 mainnet always refused. Keys only from env; local default = Hardhat's public test keys, only for 31337. Never log keys.
Measure per action: sign, submit, confirm ms and gasUsed (monotonic clock), saved as JSONL.
gateway.py: can_trade / max_order_bps reads by address; on RPC failure fail closed (no trade), configurable, stated.
Tests start their own Hardhat node on a free port and stop it. Cover happy path, duplicate submit, crash after send before record, RPC down then up,
 nonce bump by lift between sign and send, expired deadline, wrong signer, wrong chain refused, gateway fail-closed, evidence recomputation.

Correction in review (before any run): "re-signed when the nonce moved" would have undone a lift or upheld appeal. Evidence observed before a
clear is rejected (ClearedAfterEvidence); only unrelated nonce races are re-signed.
Residual race: a clear mined between the bridge's check and its send is caught by the contract nonce.

Validation-seed check (1000..1049, oracle detector; test seeds not run). Mean harm, no enforcement -> perfect detector:
 ring_partial 4,898 -> 23,218 (enforcement makes it worse: capping or freezing sellers removes competition, and honest outsiders already hold prices down);
 ring_full 459,809 -> 337,724 (prevents 27%). So the registered ring_partial break-even is expected not to exist at any AUROC. Disclosed before the test run.
Second validation-seed finding: "net" as registered counts honest sellers' windfall from frozen rivals as a benefit. Oracle, ring_partial: harm prevented -18,321
 but net only -3,014, because honest sellers gain 15,307. Harm prevented must be read first; a losses-only version of net is proposed (not yet adopted).

## Amendment A1 (written after the two validation-seed findings above, before any test-seed run)
A1.1 The registered ring_partial analysis stays, unchanged, at standby=0 and is reported first.
A1.2 ring_full becomes a second primary, same rho grid {0,0.5,0.9}. Both primaries are always reported together.
A1.3 Standby sellers S in {0,2}. Idle unless core sellers are frozen; active count in a round = min(S, number of frozen core sellers), lowest index first.
 Always honest, same bid rule, m counts every active seller. Cost = own draw 80..100 (new RNG stream, so existing draws do not change) + premium 10
 (conservative: entrants are worse than incumbents); premium 0 is a sensitivity. Uncapped, not scored, never penalised (simplification, stated).
 Throttling does not activate them. The counterfactual has no enforcement, so they are never active there. Bid-only heuristic still sees core bids only.
 With any outsider active (honest core or standby) a ring bids as if m = active outsiders + 1, in ring_full too. Otherwise the ring would lose every
 round to standby sellers by construction. With no outsider active ring_full bids 0.95*reserve as before.
 standby=0 must reproduce the pre-amendment code exactly (bit-identical per-seed rows).
A1.4 net_registered = harm prevented - sum of honest core loss (signed, as before). net_losses_only = harm prevented - sum of max(0, honest core loss),
 summed per seller. Break-even is computed and reported for both; net_losses_only is the headline. Standby profit is reported, never counted in net.
 Because the net_losses_only <= net_registered always, this change can only make enforcement look worse.
A1.5 Outside price sensitivity (120, 200) runs for both primaries at both S. Nothing else changes; no parameter is re-tuned.
Expected direction is not assumed: standby may or may not rescue enforcement, and either result is reported.
