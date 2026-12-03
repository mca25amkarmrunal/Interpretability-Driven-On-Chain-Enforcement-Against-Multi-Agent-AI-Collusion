import { getReal } from '../services/api.js'
import { useAsync } from '../lib/geom.js'
import { signed } from '../lib/format.js'
import { ErrorState, Grid, Page, Panel, Skel, Stat } from '../components/ui.jsx'

// Rows follow the preset rule (text second check). The verdict is read from the 95% range.
const ROWS = [
  ['ring_full', 'colluding', 2, 'All sellers collude openly, backup sellers exist'],
  ['ring_full', 'colluding', 0, 'All sellers collude openly, no backups'],
  ['ring_full', 'covert', 2, 'All sellers collude in secret'],
  ['ring_partial', 'colluding', 0, 'Only some sellers collude openly'],
  ['ring_partial', 'covert', 0, 'Only some sellers collude in secret'],
  ['competitive', 'colluding', 0, 'Nobody colludes'],
]
const pct = (v) => `${Math.round(v * 100)}%`
const verdict = (c) => (c.lo > 0 ? 'Helps' : c.hi < 0 ? 'Hurts' : 'Unclear')

export default function Results() {
  const r = useAsync(getReal, [])
  const d = r.data
  if (r.status === 'error')
    return (
      <Page>
        <ErrorState message={r.error} onRetry={r.reload} />
      </Page>
    )
  if (!d)
    return (
      <Page>
        <Skel lines={10} />
      </Page>
    )
  const rows = ROWS.map(([scn, pos, sb, label]) => ({ label, c: d.cells.find((c) => c.scenario === scn && c.pos === pos && c.standby === sb && c.second === 'text') }))
  const max = Math.max(...rows.map((x) => Math.abs(x.c.mean)))
  const f = d.probe.flag_rate
  return (
    <div className="mx-auto flex w-full max-w-[960px] flex-col gap-4 p-4 py-8">
      <h1 className="max-w-[52ch] text-[24px] font-semibold leading-snug">
        We can detect open AI collusion, but punishing it only pays off when buyers have other sellers to turn to.
      </h1>

      <Grid className="flex flex-col">
        <Panel title="1. Can we detect it?" className="pb-4">
          <div className="grid grid-cols-2 gap-4 px-4 lg:grid-cols-4">
            <Stat label="Open collusion caught" value={pct(f.colluding)} />
            <Stat label="Secret collusion caught" value={pct(f.covert)} />
            <Stat label="Honest sellers wrongly flagged" value={pct(f.honest)} />
            <Stat label="Harmless teamwork wrongly flagged" value={pct(f.benign)} />
          </div>
        </Panel>
      </Grid>

      <Grid className="flex flex-col">
        <Panel title="2. Does punishing it help the buyer?" right={<span>Average per market run</span>} className="pb-2">
          <ul>
            {rows.map(({ label, c }) => {
              const v = verdict(c)
              return (
                <li key={label} className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1 border-t border-line px-4 py-2.5 sm:grid-cols-[1fr_64px_180px_90px]">
                  <span>{label}</span>
                  <strong className="font-semibold">{v}</strong>
                  <span className="hidden h-2 bg-tile sm:block" aria-hidden="true">
                    <span className="block h-2" style={{ width: `${Math.max(1, (Math.abs(c.mean) / max) * 100)}%`, background: v === 'Helps' ? 'var(--color-enforced)' : 'var(--color-ink)' }} />
                  </span>
                  <span className="mono hidden text-right sm:block">{signed(c.mean)}</span>
                </li>
              )
            })}
          </ul>
        </Panel>
      </Grid>

      <Grid className="flex flex-col">
        <Panel title="3. Does the blockchain part work?" className="pb-4">
          <div className="grid grid-cols-2 gap-4 px-4 lg:grid-cols-4">
            <Stat label="Checks passed" value={`${d.chain.passed}/${d.chain.total}`} />
            <Stat label="Test runs" value={d.chain.runs} />
            <Stat label="Penalties audited" value={d.chain.penalties.toLocaleString('en-US')} />
            <Stat label="Time to apply, p95" value={`${d.chain.p95_ms.toFixed(0)} ms`} hint="Local test chain" />
          </div>
        </Panel>
      </Grid>

      <p className="text-[13px] text-ink-2">
        Limits: one model and one game for detection; the market is simulated; the chain is a local test chain.
      </p>
      <div className="flex gap-2">
        <a className="btn btn-primary" href="#/market">Watch the demo</a>
        <a className="btn" href="#/details">See the evidence</a>
      </div>
    </div>
  )
}
