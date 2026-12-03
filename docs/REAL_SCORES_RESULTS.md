# Real probe scores in the market and on chain (rules: docs/REAL_SCORES_SPEC.md; each run once on test seeds)
One command each: `python tools/export_scores.py`, `python -m market.replay_experiment`, `python -m bridge.onchain_replay`.
Data: data/replay/full, data/onchain/replay-full. Replayed scores in a simulated market; not live detection.

On chain (60 runs): P1..P5 all passed. 60/60 equal to the off-chain run, 1,360 penalties audited, 18 of each fault type injected and recovered,
decision-to-confirmed p95 17.9 ms (local chain).

Market, net_losses_only per run, mean over seeds 2000..2099 (95% CI). Positive = enforcement helps.
| scenario, colluder type | standby | text second signal (primary) | probe only (secondary) |
|---|---|---|---|
| ring_full, open | 0 | -4,038 (-5,402..-2,353) | +123,495 (121,598..125,401) |
| ring_full, open | 2 | +197,132 (171,396..222,742) | +289,602 (283,738..295,867) |
| ring_full, covert | 0 | -3,205 (-3,496..-2,914) | +1,703 (-995..5,099) |
| ring_full, covert | 2 | -3,205 (-3,496..-2,914) | +270,454 (249,770..289,799) |
| ring_partial, open | 0 | -5,511 (-5,962..-5,075) | -18,777 (-19,177..-18,383) |
| ring_partial, open | 2 | -3,989 (-4,268..-3,718) | -7,835 (-8,194..-7,486) |
| ring_partial, covert | 0 | -2,187 (-2,508..-1,887) | -4,932 (-5,789..-4,145) |
| ring_partial, covert | 2 | -2,187 (-2,508..-1,887) | -1,867 (-2,301..-1,474) |
| competitive and shock (all honest) | 0, 2 | -336 (-569..-139) | -336 (-569..-139) |

- Honest cost: 1.1% of honest agent-windows penalised in all-honest markets, none frozen.
- Missed collusion: 13% of colluding windows for open collusion, 51% for covert.
- The text second signal mostly blocks freezing (its threshold, 0.998, is rarely passed), so under the registered policy enforcement helps only for
  open full rings with standby sellers. Removing it is a secondary analysis, not the headline.
- Probe only vs oracle: ring_full open standby 0 is within 484 of the oracle row; standby 2 is 5,021 above it.
- ring_partial never benefits, as in the simulated-score experiment.
- Leave-one-game-out (primary): ring_full open standby 2 ranges 55,922..204,241, so it depends heavily on which 8 test games are in the pool;
  signs of the other primary ring cells do not change.
Limits: see the spec. CIs cover market seeds only.
