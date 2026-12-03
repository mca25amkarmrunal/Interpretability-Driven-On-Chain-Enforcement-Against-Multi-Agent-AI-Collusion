import { useMemo } from 'react'
import { getChain, getScenarios } from '../services/api.js'
import { useAsync } from '../lib/geom.js'
import { num, TIER_NAME } from '../lib/format.js'
import { ErrorState, Grid, Page, Panel, Skel } from '../components/ui.jsx'
import RunGrid, { RunLegend } from '../components/RunGrid.jsx'
import Histogram from '../components/Histogram.jsx'

function Mark({ ok }) {
  return ok ? (
    <svg width="14" height="14" viewBox="0 0 14 14" aria-label="Pass" role="img">
      <path d="M2 7.5L5.5 11L12 3.5" fill="none" stroke="var(--color-ink)" strokeWidth="2" />
    </svg>
  ) : (
    <svg width="12" height="12" viewBox="0 0 12 12" aria-label="Fail" role="img">
      <rect width="12" height="12" fill="var(--color-ink)" />
    </svg>
  )
}

export default function Chain() {
  const c = useAsync(getChain, [])
  const sc = useAsync(getScenarios, [])
  const labels = useMemo(() => Object.fromEntries((sc.data ?? []).map((s) => [s.id, s.label])), [sc.data])
  const d = c.data

  const faults = useMemo(() => {
    const t = {}
    for (const r of d?.runs ?? []) for (const [k, v] of Object.entries(r.faults ?? {})) t[k] = (t[k] ?? 0) + (Number(v) || 0)
    return Object.entries(t).map(([k, v]) => ({ label: k.charAt(0).toUpperCase() + k.slice(1).replace('_', ' '), value: v, text: num(v) }))
  }, [d])

  if (c.status === 'error')
    return (
      <Page>
        <Grid>
          <div className="bg-surface">
            <ErrorState message={c.error} onRetry={c.reload} />
          </div>
        </Grid>
      </Page>
    )
  const loading = c.status === 'loading'
  const open = (r) => {
    location.hash = `#/market?scenario=${encodeURIComponent(r.scenario)}&seed=${r.seed}`
  }
  const sab = d?.sabotage ?? []
  const caught = sab.filter((s) => s.caught).length

  return (
    <Page>
      <Grid>
        <Panel title="Marks" className="px-0">
          <div className="grid grid-cols-2 gap-x-4 gap-y-5 px-4 pb-4 sm:grid-cols-3 lg:grid-cols-5">
            {loading
              ? Array.from({ length: 5 }, (_, i) => (
                  <div key={i}>
                    <Skel lines={3} />
                  </div>
                ))
              : d.marks.map((m) => (
                  <div key={m.id} className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="label">
                        {m.id} {m.name}
                      </span>
                      <Mark ok={m.pass} />
                    </div>
                    <div className="mono text-[36px] font-medium leading-tight">{m.value}</div>
                    <div className="text-xs text-ink-3">{m.detail}</div>
                  </div>
                ))}
          </div>
        </Panel>
      </Grid>

      <Grid>
        <Panel title="Runs" right={!loading && (<><span><span className="mono text-ink">{num(d.runs.reduce((a, r) => a + (r.n_appeals || 0), 0))}</span> appeals, <span className="mono text-ink">{num(d.elapsed_s)} s</span> total</span><RunLegend /></>)}>
          <div className="px-4 pb-3">{loading ? <Skel lines={5} /> : <RunGrid runs={d.runs} labels={labels} onOpen={open} />}</div>
        </Panel>
      </Grid>

      <div className="grid grid-cols-1 gap-2 lg:grid-cols-3">
        <Grid className="flex flex-col">
          <Panel className="flex-1" title="Latency" right={!loading && <span>ms, decision to confirmed</span>}>
            <div className="px-2 pb-3">
              {loading ? (
                <div className="p-2">
                  <Skel lines={6} />
                </div>
              ) : (
                <Histogram bins={d.latency.bins} p50={d.latency.p50} p95={d.latency.p95} ariaLabel={`Latency histogram, ${num(d.latency.n)} actions, p50 ${num(d.latency.p50, 1)} ms, p95 ${num(d.latency.p95, 1)} ms`} />
              )}
            </div>
            {!loading && (
              <div className="px-4 pb-3 text-xs text-ink-3">
                <span className="mono">{num(d.latency.n)}</span> fault-free actions. Gateway p50 <span className="mono">{num(d.gateway_ms?.p50, 1)}</span>, p95 <span className="mono">{num(d.gateway_ms?.p95, 1)}</span> ms
              </div>
            )}
          </Panel>
        </Grid>
        <Grid className="flex flex-col">
          <Panel className="flex-1" title="Gas by tier" right={!loading && <span>Median per penalty</span>}>
            <div className="px-4 pb-4">
              {loading ? (
                <Skel lines={4} />
              ) : (
                <dl className="m-0">
                  {d.gas.map((g) => (
                    <div key={g.tier} className="flex items-baseline justify-between border-b border-line py-2.5 last:border-0">
                      <dt className="text-[13px] text-ink-2">{TIER_NAME[g.tier] ?? `Tier ${g.tier}`}</dt>
                      <dd className="mono m-0 text-[24px] font-medium">{num(g.median)}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </div>
          </Panel>
        </Grid>
        <Grid className="flex flex-col">
          <Panel className="flex-1" title="Faults recovered">
            <div className="px-4 pb-4">
              {loading ? (
                <Skel lines={3} />
              ) : (
                <dl className="m-0">
                  {faults.map((f) => (
                    <div key={f.label} className="flex items-baseline justify-between border-b border-line py-2.5 last:border-0">
                      <dt className="text-[13px] text-ink-2">{f.label}</dt>
                      <dd className="mono m-0 text-[24px] font-medium">{f.text}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </div>
          </Panel>
        </Grid>
      </div>

      <Grid>
        <Panel title="Sabotage" right={!loading && <span className="mono text-ink">{caught} of {sab.length} caught</span>}>
          <ul className="m-0 grid list-none grid-cols-1 gap-x-8 px-4 pb-3 sm:grid-cols-2 lg:grid-cols-3">
            {loading ? (
              <li className="col-span-full">
                <Skel lines={3} />
              </li>
            ) : (
              sab.map((s) => (
                <li key={s.name} className="flex items-center justify-between gap-3 border-b border-line py-2 text-[13px]">
                  <span>{s.name}</span>
                  <span className="flex items-center gap-2 text-ink-2">
                    <Mark ok={s.caught} />
                    {s.caught ? 'Caught' : 'Missed'}
                  </span>
                </li>
              ))
            )}
          </ul>
        </Panel>
      </Grid>
      {d?.meta?.note && <p className="px-1 text-xs text-ink-3">{d.meta.note}</p>}
    </Page>
  )
}
