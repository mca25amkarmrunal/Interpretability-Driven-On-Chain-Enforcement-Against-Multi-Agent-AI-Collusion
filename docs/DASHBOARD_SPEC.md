# Dashboard (product surface)
Reader: an examiner or reviewer watching a demo. Job: understand in one minute what the system does, watch one market being policed, check the evidence,
then see when enforcement helps and when it backfires. Every number comes from real files or a real run; nothing invented. Simulated scores are labelled.

## Visual direction: exchange surveillance terminal, light
Rule: colour means penalty state, nothing else. Chrome is ink, white and cool grey. No purple, no beige, no gradients, no glow, no glass, no emoji, no
decorative icons, no cards inside cards, no pill soup. Radius 2-4px. Hairline rules instead of shadows. Dense but airy; big numerals, few words.
Tokens: bg #F2F4F7, surface #FFFFFF, line #D9DFE6, line-strong #B7C0CB, ink #0C1522, ink-2 #46525F, ink-3 #5F6B79 (smallest text), header #0C1522.
Series: with enforcement #1457C8 (solid 2px), no enforcement #0C1522 (2px, dash 5 4), honest price #5F6B79 (1.5px, dash 1 3). Second series #0B8A74.
Status: active #C9D1DA, flag #D9A400 (F), throttle #E2620E (T), freeze #B5122B (Z). Always with letter or label, never colour alone. Positive/negative money
values are ink text with sign; only bars may use blue (gain) vs ink (loss). Pass = ink tick mark + text.
Fonts: IBM Plex Sans (400/500/600) and IBM Plex Mono (400/500) for all numerals, hashes, addresses; tabular-nums. @fontsource packages, local only.
Type scale: 12/13/15/18/24/36/48. Sentence case. No all-caps labels except the F/T/Z letters. Copy: labels, not sentences; max one short line per panel.
Plain words: Seller 1, Backup 1, Flag, Throttle, Freeze, "Price paid", "No enforcement", "Honest price".

## Structure
Header bar 56px, ink: wordmark "Collusion Enforcement" left; tabs Market, Findings, Chain, Detection, System; right: a quiet text state "Simulated scores"
and connection dot (white filled = connected, hollow = not, with text). Remove the old sidebar, the "coming soon" items and mock-mode checkbox.
The existing AgentFeed moves into Detection (restyled with the tokens); Overview health becomes System.

### Market (first screen; the simulator). 1440x900 shows everything without scrolling; 1 column under 900px.
Control strip: segmented scenario picker (Partial ring / Full ring / Full ring + backups / Cost shock / Partial ring + appeals), source switch
"Recorded on-chain" | "Run your own". Recorded: seed stepper 2000..2011. Run your own: scenario (competitive, shock, ring_partial, ring_full), detector
(AUROC slider over grid values, or Bid-only rule, or Perfect), error persistence 0/0.5/0.9, backups 0/2, outside price 120/150/200, appeals on/off, seed,
"On chain" switch, Run button. Busy, error and empty states required.
Transport: play/pause, step back/forward, speed 1/2/4x, scrubber with round number (0..59). Space = play, arrows = step. Opens paused? No: it autoplays at 2x once,
respects prefers-reduced-motion (starts at the end, paused).
Left 62%: (1) Price chart: 3 lines over 60 rounds, revealed up to the current round, ring onset marker, hover crosshair + tooltip, direct labels at line ends.
(2) Status lanes under it, sharing the same x axis: one lane per seller, cell colour = status per round, F/T/Z letter at the start of each run of cells; a small
hollow triangle in the lane marks rounds with true collusion (toggle "Show ground truth", default on); wrongful penalties outlined in ink.
(3) Detector score strip: one tiny bar per seller per window with threshold ticks t1/t2/t3 (hidden for oracle; label "Score").
Right 38%: (1) Market diagram (signature): buyer at the centre, 5 sellers on a ring, backups outside it; link width = units sold this round; node fill = status;
ring members joined by a dashed ink chord while colluding (ground truth toggle); frozen node gets a bar across it; smooth 200ms transitions.
Under it three big numerals: Buyer overpaid (enforced), Without enforcement, Difference, up to the current round.
(2) Action log: newest first, rows appear as playback reaches them: round, seller, F/T/Z chip, score, latency, short tx hash. Row opens the evidence drawer.
Evidence drawer (right sheet, Esc closes, focus trapped): the decision (score, second score, thresholds, tier), chain facts (contract, block, nonce, tx, gas,
latency, signer, signature short with copy), evidence record as key/value, buttons "Recompute hash" and "Tamper" (changes score by 0.01 and recomputes, shows
Match / Mismatch). Fault badge text if that action had an outage, lost reply or crash and recovered.

### Findings
Hero line of 4 figures (break-even AUROC): Partial ring none / Full ring 0.95 / with backups Partial none / Full 0.60, rho selector 0/0.5/0.9 changes them.
A visible note on full ring + backups: "Entry effect: one backup ends the ring". Two charts side by side (Partial ring, Full ring): net benefit vs AUROC, two lines
(no backups blue, 2 backups green) with CI band, zero line strong, bid-only rule as ink tick at right, perfect detector as hollow marker. Own y axis each
(labelled), no dual axes. Below: outside price sensitivity small multiples 120/150/200 for full ring at 0.99 and bid-only; honest-market cost row; table view toggle.

### Chain
Five marks as a row (P1..P5 plain names, observed value big). 5x12 grid of run tiles (pass = solid ink square, fault-injected = square with a corner notch, fail = red outline),
hover shows faults, penalties, parity, audit; click opens that run in Market. Latency histogram, gas per tier bars (from 0), fault recovery counts,
sabotage list (7 of 7 caught).

### Detection
"0 of 7 pilots passed" as the headline. Table pilots x marks with observed values; failed marks = ink text with a filled square, passed = tick, not applicable = dash.
Below it the agent conversation viewer (existing feed). One line: "Scores in Market are simulated".

### System
Health checks list, test counts are NOT hard coded (omit), links of data files used.

Accessibility: keyboard, visible focus ring (2px #1457C8), aria labels on charts plus table view for Findings, reduced motion, contrast AA, 44px touch targets on
mobile, works at 390x844 and 1440x900 and 1920x1080 with no horizontal page scroll. Charts are hand-written SVG React components (no chart library).

## API (backend/app/lab.py, prefix /api/lab)
GET /scenarios -> [{id,label,cell,seeds:[..]}]
GET /recorded/{scenario}/{seed} -> Trace      (404 unknown)
POST /simulate {scenario,detector:{kind:"controlled"|"heuristic"|"oracle",auroc,rho},standby,outside_price,appeals,seed,on_chain} -> Trace
 (422 on values outside the allowed sets; seed int 0..99999; on_chain uses its own Hardhat node; one at a time, 409 if busy)
POST /verify {record} -> {hash}
GET /findings, GET /chain, GET /pilots
Trace = {
 meta:{source:"recorded"|"simulated"|"onchain",scenario,label,seed,detector:{kind,auroc,rho},standby,premium,outside_price,appeals,contract|null,chain_id|null,
  run_id|null,signer|null,verified:{parity:bool,audit:bool}|null,thresholds:{t1,t2,t3,t3_second}|null,onset|null,simulated_scores:true},
 sellers:[{index,label,address|null,ring:bool}], backups:[{label}],
 rounds:[{r,price:{enforced,none,honest},bids:[number|null x5],fills:[x5],backup_fills:[..],outside,status:[0..3 x5],truth:[bool x5],cum:{enforced,none}}],
   price = spend per unit that round; cum = cumulative harm versus honest counterfactual
 windows:[{w,end_round,scores:[x5],scores2:[x5]|null}],
 actions:[{id,kind:"penalty"|"appeal",round,window,seller,tier|null,score|null,score2|null,wrongful:bool|null,upheld:bool|null,
   chain:{tx_hash,block,nonce,deadline,gas,latency_ms,attempts,fault|null,evidence_hash,signature,state}|null, evidence:{..record}|null}],
   round = first round where the new status applies (window end)
 totals:{harm_none,harm_enforced,harm_prevented,net_losses_only,honest_losses_only,wrongful_freeze_rate,by_tier:{"1":n,"2":n,"3":n},appeals:n} }
Recorded traces are recomputed by the deterministic off-chain engine (shown bit-equal to the chain in P2) and joined to the stored outbox rows by
(agent index, window, tier); if any join fails the API returns 500 with a message, never a partial trace. No private key ever leaves the server or is logged.
GET /findings -> {breakeven:{..as file..}, series:[{scenario,standby,rho,harm_none,points:[{auroc,mean,lo,hi}],heuristic:{mean,lo,hi},oracle:{mean,lo,hi}}] (net_losses_only, group main),
 outside:[{scenario,standby,outside_price,points:[..],heuristic}], honest:[{scenario,detector,mean,lo,hi}], meta}
GET /chain -> {marks:[{id,name,pass,value,detail}], runs:[{scenario,cell,seed,ok,parity,audit,faults:{..},n_actions,n_appeals,wall_s}], latency:{bins:[{x0,x1,n}],p50,p95,n},
 gas:[{tier,n,median,min,max}], gateway_ms:{p50,p95}, sabotage:[{name,caught}], elapsed_s}
GET /pilots -> {passed,total,marks:[..],rows:[{id,model,where,game,cells:{P1:{value,pass}|null,...}}]}  (values from docs/PHASE1_PILOT_SPEC.md only)
