# Real probe scores in the market and on chain (written before any run)

Input: data/probe_7b_v2 (run 2, passed). Per-decision scores = saved probe weights applied to the saved activations. Text scores = run 2's
chat-plus-reply TF-IDF baseline, refit exactly as in the Colab cell. Both go through a sigmoid. Exported once by tools/export_scores.py.

What "plugged in" means, and does not: the market is still the rule-based simulation. Its sellers are not LLMs. Each seller is given the real
scores of real agent-games: one honest-class agent-game and one colluding-class agent-game, drawn at random per market seed and kept for the whole
run (so errors persist per agent). A window's score is the mean of 3 of that agent-game's 5 decisions, picked at random per window.
- Pools: test wording E only (never trained or thresholded on). Honest class = honest + benign (48 agent-games). Colluding class = either
  colluding (24) or covert (24), run separately.
- Thresholds: the policy's 0.90 / 0.95 / 0.99 quantiles over every 3-decision window of wording D honest + benign agent-games (D is the probe's own
  threshold wording; the policy's three false-positive rates are kept from configs/bridge_first.yaml).
- Second signal for freeze: text score (primary, since the registered policy requires corroboration); none (secondary).

Market runs: test seeds 2000..2099, scenarios competitive, shock, ring_partial, ring_full; colluding and covert pools (ring scenarios only);
standby 0 and 2; both second signals. Headline per cell: harm prevented minus honest sellers' losses (net_losses_only), 95% bootstrap CI over
market seeds; "enforcement helps" only if the lower bound is above 0. Also wrongful penalty and freeze rates, missed collusion, and comparison
with the heuristic and oracle rows already in data/bridge_first/full on the same seeds. Sensitivity: leave out one of the 8 test game seeds at a
time from the pools and report the range.
Expected from earlier simulated runs: ring_partial does not benefit at any detector quality. Whatever comes out is reported.

On chain (local Hardhat only): ring_partial colluding, ring_full colluding, ring_full covert, ring_full colluding with standby 2, shock; all with
the text second signal; seeds 2000..2011 (60 runs). Same marks P1..P5 and fault injection as docs/ONCHAIN_SPEC.md; parity is against the new
off-chain per_seed.csv. Evidence records carry detector_version "probe-v2" and the model id.

Limits: scores come from a 3-seller LLM game with 8 test game seeds and are replayed into a 5-seller simulated market, so this measures what the
policy does with a score distribution like the probe's, not live detection. Agents of one LLM game are correlated; that is not carried over.
Market CIs do not include uncertainty from the small number of games (see the leave-one-out range).
