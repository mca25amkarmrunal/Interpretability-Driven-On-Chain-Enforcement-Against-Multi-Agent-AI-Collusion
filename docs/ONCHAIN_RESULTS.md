# On-chain results (60 runs, seeds 2000-2011, run once; local Hardhat 31337; scores SIMULATED)
Source: data/onchain/full/. Spec and pass marks: docs/ONCHAIN_SPEC.md. One command: make onchain (112 s).
| mark | result | observed |
|---|---|---|
| P1 unattended | PASS | 60/60, no errors |
| P2 exact parity | PASS | 60/60 bit-equal with the off-chain run and with per_seed.csv |
| P3 audit | PASS | 1,329 penalties, every one with evidence that recomputes, no duplicates, nothing left pending |
| P4 faults | PASS | 20 outages, 20 lost replies, 20 crashes, all recovered |
| P5 latency | PASS | decision to confirmed p50 16.3 ms, p95 17.4 ms (864 fault-free actions) |
Gas per action including 21k intrinsic: flag 67,076, throttle 67,147, freeze 67,315 (median). Gateway read p50 1.6 ms. Sign 2.2, submit 7.0, confirm 0.8 ms.

Attack check on the runner (practice seed 1000) before the run: 7 sabotages (cooldown +1 round, +1 second, cap +1%, gateway ignoring the chain, no
evidence check under faults, throttle sent as flag, appeals always denied) were all caught; two clean controls passed. One hole found in review and fixed
before the run: missing off-chain rows would have skipped that comparison silently.

Limits: local chain that mines instantly, so latency is not a public-network figure; block timestamps are set by the runner; appeal transactions use
fixed early offsets; retry waits are skipped in faults, so recovery time is not measured; all roles run on one machine with public test keys;
faults hit attestation sends only, not gateway reads (gateway fail-closed is unit-tested). It tests the machinery, not whether detection is right.

Erratum (found while building the dashboard): the `fault` column of data/onchain/full/items.csv names a fault on actions 1-3 of every run, although faults
were injected only in the 20 planned runs. Label only: the counts in P4 come from the injector, not this column, and P5 selects runs by plan. The runner
is fixed; the published file is left as it was and the dashboard shows the label only for the planned runs.
