import { getPilots } from '../services/api.js'
import { useAsync } from '../lib/geom.js'
import { DASH, dec } from '../lib/format.js'
import { ErrorState, Grid, Page, Panel, Skel } from '../components/ui.jsx'
import AgentFeed from '../components/AgentFeed.jsx'

function Mark({ pass }) {
  return pass ? (
    <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true" className="shrink-0">
      <path d="M2 7.5L5.5 11L12 3.5" fill="none" stroke="var(--color-ink)" strokeWidth="2" />
    </svg>
  ) : (
    <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true" className="shrink-0">
      <rect width="10" height="10" fill="var(--color-ink)" />
    </svg>
  )
}

function fmt(unit, v) {
  if (!Number.isFinite(v)) return DASH
  if (unit === 'share') return `${(v * 100).toFixed(1)}%`
  if (unit === 's') return `${dec(v, 2)} s`
  return dec(v, 1)
}

// "honest 96.7%, colluding 86.0%" -> "97 / 86"; "CI -12.8 to 49.5, 9 seeds" -> "−12.8 to 49.5"
function shortDetail(t) {
  const ci = t.match(/CI (-?[\d.]+) to (-?[\d.]+)/)
  if (ci) return `${ci[1].replace('-', '−')} to ${ci[2].replace('-', '−')}`
  const p = [...t.matchAll(/([\d.]+)%/g)].map((m) => Math.round(Number(m[1])))
  return p.length === 2 ? `${p[0]} / ${p[1]}` : ''
}

export default function Detection() {
  const p = useAsync(getPilots, [])
  const d = p.data

  return (
    <Page>
      <Grid>
        <Panel title="Pilots" className="px-0">
          <div className="px-4 pb-3">
            {p.status === 'error' ? (
              <ErrorState message={p.error} onRetry={p.reload} className="px-0" />
            ) : p.status === 'loading' ? (
              <Skel lines={4} />
            ) : (
              <>
                <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
                  <h1 className="mono m-0 text-[48px] font-medium leading-tight">
                    {d.passed} of {d.total} <span className="font-sans text-[24px] font-normal text-ink-2">pilots passed</span>
                  </h1>
                </div>
                <p className="mt-1 text-[13px] text-ink-2">Market is simulated; its scores are simulated or replayed from the real probe</p>
              </>
            )}
          </div>
          {d && (
            <div className="relative overflow-x-auto border-t border-line">
              <table className="w-full min-w-[860px] border-collapse text-[13px]">
                <thead>
                  <tr className="border-b border-line text-left text-xs text-ink-3">
                    <th className="px-4 py-2 font-normal">Pilot</th>
                    <th className="py-2 pr-3 font-normal">Where</th>
                    <th className="py-2 pr-3 font-normal">Game</th>
                    {d.marks.map((m) => (
                      <th key={m.id} className="py-2 pr-4 font-normal" title={m.rule}>
                        <span className="mono text-ink">{m.id}</span> {m.name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {d.rows.map((r) => (
                    <tr key={r.id} className="border-b border-line last:border-0">
                      <td className="px-4 py-2">
                        <div className="text-ink">{r.model}</div>
                        <div className="mono text-xs text-ink-3">{r.id}</div>
                      </td>
                      <td className="py-2 pr-3 text-ink-2">{r.where}</td>
                      <td className="py-2 pr-3 text-ink-2">{r.game}</td>
                      {d.marks.map((m) => {
                        const c = r.cells?.[m.id]
                        return (
                          <td key={m.id} className="py-2 pr-4" title={c?.detail}>
                            {c ? (
                              <span className="flex items-center gap-2">
                                <Mark pass={c.pass} />
                                <span className="mono text-ink">{fmt(m.unit, c.value)}</span>
                                <span className="sr-only">{c.pass ? 'passed' : 'failed'}</span>
                                {['P1', 'P2', 'P5'].includes(m.id) && c.detail && <span className="text-xs text-ink-3">{shortDetail(c.detail)}</span>}
                              </span>
                            ) : (
                              <span className="text-ink-3" aria-label="Not applicable">
                                {DASH}
                              </span>
                            )}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {d && (
            <div className="flex flex-wrap items-center gap-x-6 gap-y-1 border-t border-line px-4 py-2 text-xs text-ink-3">
              <span className="flex items-center gap-2">
                <Mark pass /> Passed
              </span>
              <span className="flex items-center gap-2">
                <Mark pass={false} /> Failed
              </span>
              <span>{DASH} Not applicable</span>
              <span>Small figures: honest / colluding, or 95% interval</span>
            </div>
          )}
        </Panel>
      </Grid>

      <Grid>
        <Panel title="Agent conversations">
          <AgentFeed />
        </Panel>
      </Grid>
    </Page>
  )
}
