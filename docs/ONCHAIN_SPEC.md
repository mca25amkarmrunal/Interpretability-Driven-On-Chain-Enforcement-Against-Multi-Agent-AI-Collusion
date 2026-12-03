# On-chain runs (written before any on-chain run)
Goal: show the whole loop (score -> policy -> signed attestation -> real contract -> gateway -> market) runs unattended and matches the off-chain
experiment exactly. Local Hardhat node only (31337), Hardhat's public test keys. It measures engineering, not detection: scores stay SIMULATED.

Runs: 60 = 5 cells x seeds 2000..2011. Same cells as data/bridge_first/full/per_seed.csv, so parity can be checked row by row:
 ring_partial|main|a0.95_r0.5_c0.5 ; ring_full|main|a0.95_r0.5_c0.5 ; ring_full|main|a0.95_r0.5_c0.5|s2 ; shock|main|heuristic ;
 ring_partial|ablation_appeals|a0.9_r0.5_c0.5 (appeals filed by the agent key, resolved by the governor, on chain).
Fresh contract per run; cooldowns = policy rounds x 1000 s; throttledMaxOrderBps from config. Gateway and policy read the CHAIN, never the Python mirror.
Time: round r starts at base + 1000 r. Agent i decides and attests at exactly base + 1000 now + 10(i+1) (always the same offset per agent, so lazy expiry
 falls on the same round as in the mirror); policy status reads use that timestamp too; gateway reads happen at base + 1000 r + 500. Appeal transactions
 likewise use fixed offsets that keep the mirror's boundary.
Evidence: full JSON record of each action is stored; an independent audit recomputes its hash and matches it to the PenaltyApplied event.
Faults, deterministic, on every run whose seed index % 3 == 0 (20 runs): at least one each of (a) RPC outage on send, (b) reply lost after the tx landed,
 (c) process crash after send, before it is recorded: the Outbox object is dropped and a new one reopened from the same file. They hit attestation sends
 only, and only if the run has at least 1, 2, 3 actions respectively; record how many were really injected.

Pass marks (all must hold)
 P1 60/60 runs finish in one unattended command with no unhandled error.
 P2 exact parity 60/60: per-round status matrix, fills, spend and every metric equal the off-chain run (floats bit-equal).
 P3 audit 100%: one PenaltyApplied event per confirmed item and per off-chain attestation, same agent/tier/order; no duplicate; every evidence hash
    recomputes; signer is the detector; no item left pending or submitted.
 P4 every injected fault recovered (parity and audit also hold on those runs), and at least 10 of each fault type really injected.
 P5 decision-to-confirmed p95 < 1 s over fault-free runs (local chain; not a public-network figure).
Report too: p50/p95 of sign, submit, confirm; gas per tier incl. the 21k intrinsic; wall time; gateway read latency. Output data/onchain/<name>/.
Negative controls (tests): a tampered evidence file, an extra event and a flipped status must each make the audit/parity check fail.
