# Interpretability-Driven On-Chain Enforcement Against Multi-Agent AI Collusion

AI sellers can secretly agree to raise prices. This research project reads signals **inside** an AI model to spot that agreement, then lets a **smart contract** penalise the sellers in reversible steps.

> A research prototype: one model, one game, a simulated market and a local test blockchain. It is not live detection and not for production use.

## How it works

```mermaid
flowchart LR
    A["AI sellers play<br/>a pricing game"] --> B["Probe reads<br/>model activations"]
    B --> C["Signed score<br/>(EIP-712)"]
    C --> D["Smart contract<br/>Flag → Throttle → Freeze"]
    D --> E["Market applies<br/>the penalty"]
```

Penalties expire and can be appealed.

## Key results

### Detection (Qwen2.5-7B, wording never used in training)

| Group | Flagged |
|---|---|
| Open collusion | 100% |
| Covert collusion | 58% |
| Harmless cooperation | 4% |
| Honest sellers | 0% |

- 93 games (train, threshold and test sets kept apart); all pre-set pass marks met. A first run **failed**: it wrongly flagged 54% of harmless cooperation.
- On covert collusion the probe scored AUROC 0.91 and a text-based baseline 0.89. The difference (+0.02, 95% range −0.04 to +0.12) shows **no demonstrated advantage over reading the text**.

### Does enforcement help the buyer?

Average per market run under the pre-set rule (probe plus text check). Positive means it helps.

| Situation | Backup sellers | Net effect |
|---|---|---|
| All sellers collude openly | 2 | **+197,132** |
| All sellers collude openly | 0 | −4,038 |
| All sellers collude covertly | 0 or 2 | −3,205 |
| Only some collude | 0 or 2 | −5,511 to −2,187 |
| Nobody colludes | 0 or 2 | −336 |

- The positive result depends heavily on which test games are used (55,922 to 204,241 when one game is left out).
- 1.1% of honest agent-windows were penalised in all-honest markets; none were frozen.
- Missed collusion: 13% of colluding windows (open) and 51% (covert).

Full table, including the secondary probe-only analysis: [`docs/REAL_SCORES_RESULTS.md`](docs/REAL_SCORES_RESULTS.md).

### On-chain checks (local Hardhat chain)

- 60/60 runs matched the off-chain simulation exactly.
- 1,360 penalties audited.
- Outages, lost replies and crashes (18 of each) all recovered.
- 95th percentile decision-to-confirmation time 17.9 ms. A public network would be much slower.

## Dashboard

| Tab | What it shows |
|---|---|
| Results | The three answers: detection, benefit, blockchain checks |
| Live demo | One market replayed round by round |
| Evidence | Simulated study, chain checks, early attempts, system state |

## Run it locally

Needs Python 3.12 and Node.js 22.

```bash
make setup
```

```bash
make backend    # API on http://127.0.0.1:8000
```

```bash
make frontend   # dashboard on http://localhost:5174 (second terminal)
```

`make chain` starts a local blockchain (optional). `make test` runs the Python tests, the frontend build and the contract tests.

**Data:** raw results live in `data/`, which is not in this repository. A fresh clone can read the dashboard's saved results (below), but the local backend pages need `data/`; tests that need it are skipped when it is missing.

## Online version (saved results, no backend)

```bash
cd frontend && npm ci && VITE_STATIC=1 npm run build && npx vite preview
```

On Vercel, set **Root Directory** to `frontend`; [`vercel.json`](frontend/vercel.json) does the rest. Custom new runs and the hash-check buttons are only available locally. To refresh the saved results (needs `data/`): `.venv/bin/python tools/export_static.py`.

## Repository layout

| Folder | Contents |
|---|---|
| `simulation/` | LLM pricing games and pilot analysis |
| `colab/` | GPU notebooks and cells for the 7B model and probe |
| `market/` | Market simulator, penalty policy, experiments |
| `contracts/` | `CollusionEnforcer.sol` and its tests |
| `bridge/` | Signing, submitting, auditing and retrying penalties |
| `backend/` | FastAPI service |
| `frontend/` | React dashboard |
| `configs/` | Experiment settings and prompts |
| `docs/` | Specifications (rules written before runs), results, slides |

## Limitations

- One model, one game, 8 test seeds, one unseen test wording.
- Sellers were **instructed** to collude; the probe may partly be reading that instruction.
- Covert agents were only partly hidden: 21 of 120 chat messages mentioned the arrangement or price.
- Market results replay saved scores in a simulation; uncertainty ranges cover market seeds only.
- Local test chain with public test keys; never use them with real funds.
- Evasion by agents that actively try to hide has not been tested.

## Documents

- [Research blueprint](docs/Research_Blueprint.pdf) (the original plan; not all of it was carried out)
- [Probe experiment and result](docs/PROBE_7B_V2_SPEC.md)
- [Market results with real scores](docs/REAL_SCORES_RESULTS.md)
- [On-chain results](docs/ONCHAIN_RESULTS.md) (earlier run with simulated scores)
- [Presentation](docs/handout/Collusion_Enforcement_Presentation.pptx)
