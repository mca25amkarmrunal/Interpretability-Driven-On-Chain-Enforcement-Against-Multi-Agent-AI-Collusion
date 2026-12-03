# Bridge-first results (test seeds 2000-2099, run once, 22,200 runs; scores SIMULATED)
Source: data/bridge_first/full/. Spec: docs/BRIDGE_FIRST_SPEC.md incl. Amendment A1. Means per run, 95% bootstrap CI. net = net_losses_only.

Break-even AUROC (same under both net definitions)
| primary | standby | rho 0 | rho 0.5 | rho 0.9 |
|---|---|---|---|---|
| ring_partial (registered) | 0 | none | none | none |
| ring_partial | 2 | none | none | none |
| ring_full | 0 | 0.95 | 0.95 | 0.99 |
| ring_full | 2 | 0.80 | 0.60 | 0.60 |

rho=0.5, net per run
| case | AUROC 0.8 | 0.95 | 0.99 | bid-only rule | oracle |
|---|---|---|---|---|---|
| ring_partial S0 (harm 5,325) | -1,704 | -7,038 | -15,052 [-15,803,-14,299] | 0 | -18,676 |
| ring_partial S2 | -1,132 | -2,851 | -6,183 | 0 | -7,679 |
| ring_full S0 (harm 468,953) | -1,490 | +8,370 [4,467,12,724] | +80,488 [73,824,86,658] | +59,500 | +123,980 |
| ring_full S2 | +78,045 [58,956,98,102] | +323,123 | +338,965 | +136,485 | +284,581 |

Honest markets: net -675 per run for controlled detectors (competitive, shock). Bid-only rule: 0 competitive, -3,250 in shock.

Reading, and limits
1. In a partial ring enforcement never helps: every controlled-detector cell shown and the oracle are negative, worse the better the detector (the bid-only rule scores 0 because it never acts). Standby reduces but does not remove the damage; at premium 0 it is near zero.
2. In a full ring without standby it helps only from 0.95 (0.99 at rho 0.9), and the sign depends on the outside price: at 200 the 0.99 detector loses 22,967.
   The 0.8 and 0.9 detectors do worse than the bid-only rule; 0.95 also loses to it (by 51,130), 0.99 beats it (by 20,987).
3. ring_full S2 is NOT evidence that weak detectors work. A check on practice seeds shows one frozen member plus one entrant moves the price from about
   190 to about 92, because by rule A1.3 the whole ring competes as soon as any outsider is present. At 0.6, only 5% of test seeds benefit.
   The gain comes from entry, and would shrink if the ring tried to hold prices. It also explains 0.99 beating the oracle: freezing all five leaves two
   entrants (price ~98.7), freezing some leaves more bidders (~93). Break-even 0.60 must be reported with this caveat.
4. Wrongful freezes are ~0 mainly because the policy needs 2-of-3 windows plus a second probe plus a prior throttle. Ring members never respond to
   penalties, standby sellers are unmonitored, and truth counts frozen members as still colluding. All are simplifications.
5. None of this says anything about activation probes: the seven pilots still stand as failed.
