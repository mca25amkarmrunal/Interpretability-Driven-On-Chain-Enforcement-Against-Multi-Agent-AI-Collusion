import { useMemo, useState } from 'react'
import { getFindings } from '../services/api.js'
import { useAsync } from '../lib/geom.js'
import { DASH, dec, kilo, signed } from '../lib/format.js'
import { ErrorState, Grid, Page, Panel, Seg, Skel, Stat } from '../components/ui.jsx'
import NetChart, { NET_SERIES } from '../components/NetChart.jsx'
import BarRow from '../components/BarRow.jsx'

const RHOS = [0, 0.5, 0.9]
const key = (scn, rho, standby) => `${scn}|rho=${Number(rho).toFixed(1)}|standby=${standby}`

function Break({ label, value, note }) {
  const none = value == null
  return (
    <div className="min-w-0">
      <div className="label">{label}</div>
      <div className={`mono text-[48px] font-medium leading-tight ${none ? 'text-ink-3' : 'text-ink'}`}>{none ? 'None' : dec(value)}</div>
      {note && <div className="text-[13px] text-ink">{note}</div>}
    </div>
  )
}

function Swatches({ series }) {
  return series.map((s) => (
    <span key={s.standby} className="flex items-center gap-2">
      <span className="inline-block h-0.5 w-4" style={{ background: s.color }} />
      {s.label}
    </span>
  ))
}

function NetTable({ series }) {
  const live = series.filter((s) => s.data)
  const pts = live[0]?.data.points ?? []
  const cell = (d) => (d ? `${signed(d.mean)}  [${signed(d.lo)}, ${signed(d.hi)}]` : DASH)
  const rows = [...pts.map((p, i) => ({ k: p.auroc, get: (s) => s.data.points[i] })), { k: 'Bid-only rule', get: (s) => s.data.heuristic }, { k: 'Perfect', get: (s) => s.data.oracle }]
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[480px] border-collapse text-[13px]">
        <thead>
          <tr className="border-b border-line text-left text-xs text-ink-3">
            <th className="px-4 py-2 font-normal">AUROC</th>
            {live.map((s) => (
              <th key={s.standby} className="px-2 py-2 text-right font-normal">
                {s.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.k} className="border-b border-line last:border-0">
              <td className="mono px-4 py-1.5">{r.k}</td>
              {live.map((s) => (
                <td key={s.standby} className="mono whitespace-nowrap px-2 py-1.5 text-right">
                  {cell(r.get(s))}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function Findings() {
  const f = useAsync(getFindings, [])
  const [rho, setRho] = useState(0.5)
  const [view, setView] = useState('chart')

  const d = f.data
  const pick = (scn, standby) => d?.series.find((s) => s.scenario === scn && s.standby === standby && s.rho === rho)
  const mk = (scn) => NET_SERIES.map((s) => ({ ...s, data: pick(scn, s.standby) }))
  const be = (scn, standby) => d?.breakeven?.[key(scn, rho, standby)]?.net_losses_only ?? null

  const outside = useMemo(() => {
    if (!d) return null
    const prices = [...new Set(d.outside.filter((o) => o.scenario === 'ring_full').map((o) => o.outside_price))].sort((a, b) => a - b)
    const blocks = prices.map((p) => {
      const rows = []
      for (const standby of [0, 2]) {
        const o = d.outside.find((x) => x.scenario === 'ring_full' && x.standby === standby && x.outside_price === p)
        const pt = o?.points.find((q) => q.auroc === 0.99)
        const lab = standby ? '2 backups' : 'No backups'
        rows.push({ label: `${lab}, 0.99`, ...(pt ?? {}), value: pt?.mean, text: kilo(pt?.mean) })
        rows.push({ label: `${lab}, bid-only`, ...(o?.heuristic ?? {}), value: o?.heuristic?.mean, text: kilo(o?.heuristic?.mean) })
      }
      return { p, rows }
    })
    const all = blocks.flatMap((b) => b.rows.flatMap((r) => [r.value, r.lo, r.hi]).filter(Number.isFinite))
    return { blocks, domain: [Math.min(0, ...all), Math.max(0, ...all)] }
  }, [d])

  const honest = useMemo(() => {
    if (!d) return []
    const find = (scenario, detector) => d.honest.find((h) => h.scenario === scenario && h.detector === detector && h.standby === 0) ?? d.honest.find((h) => h.scenario === scenario && h.detector === detector)
    return [
      ['Competitive, AUROC 0.95', find('competitive', 'auroc_0.95')],
      ['Cost shock, AUROC 0.95', find('shock', 'auroc_0.95')],
      ['Competitive, bid-only', find('competitive', 'heuristic')],
      ['Cost shock, bid-only', find('shock', 'heuristic')],
    ]
  }, [d])

  if (f.status === 'error')
    return (
      <Page>
        <Grid>
          <div className="bg-surface">
            <ErrorState message={f.error} onRetry={f.reload} />
          </div>
        </Grid>
      </Page>
    )

  const loading = f.status === 'loading'
  return (
    <Page>
      <Grid className="flex flex-col">
        <Panel
          title="Break-even AUROC"
          right={
            <>
              <span className="hidden sm:inline">Error persistence</span>
              <Seg label="Error persistence" value={rho} onChange={setRho} options={RHOS.map((v) => ({ value: v, label: String(v) }))} />
              <Seg label="View" value={view} onChange={setView} options={[{ value: 'chart', label: 'Chart' }, { value: 'table', label: 'Table' }]} />
            </>
          }
          className="px-0"
        >
          <div className="grid grid-cols-2 gap-x-4 gap-y-6 px-4 pb-5 pt-1 lg:grid-cols-4">
            {loading ? (
              <div className="col-span-full">
                <Skel lines={3} />
              </div>
            ) : (
              <>
                <Break label="Partial ring, no backups" value={be('ring_partial', 0)} />
                <Break label="Full ring, no backups" value={be('ring_full', 0)} />
                <Break label="Partial ring, 2 backups" value={be('ring_partial', 2)} />
                <Break label="Full ring, 2 backups" value={be('ring_full', 2)} note="Entry effect: one backup ends the ring" />
              </>
            )}
          </div>
        </Panel>
      </Grid>

      <div className="grid grid-cols-1 gap-2 lg:grid-cols-2">
        {[
          ['ring_partial', 'Partial ring'],
          ['ring_full', 'Full ring'],
        ].map(([scn, title]) => (
          <Grid key={scn}>
            <Panel title={title} right={!loading && <Swatches series={NET_SERIES} />}>
              {loading ? (
                <div className="p-4">
                  <Skel lines={8} />
                </div>
              ) : view === 'chart' ? (
                <div className="px-2 pb-3">
                  <NetChart series={mk(scn)} ariaLabel={`${title}: net benefit per run against detector AUROC, with and without backups. Positive helps, negative hurts.`} />
                </div>
              ) : (
                <NetTable series={mk(scn)} />
              )}
            </Panel>
          </Grid>
        ))}
      </div>

      <Grid className="flex flex-col">
        <Panel title="Outside price" right={<span>Full ring, net per run, same scale</span>}>
          {loading ? (
            <div className="p-4">
              <Skel lines={4} />
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-x-8 gap-y-4 px-4 pb-4 md:grid-cols-3">
              {outside.blocks.map((b) => (
                <div key={b.p}>
                  <div className="mb-1 flex items-baseline gap-2 border-b border-line pb-1">
                    <span className="label">Outside price</span>
                    <span className="mono text-[18px] font-medium">{b.p}</span>
                  </div>
                  {view === 'chart' ? (
                    <BarRow rows={b.rows} tone="net" domain={outside.domain} labelW={136} valueW={72} ariaLabel={`Outside price ${b.p}`} />
                  ) : (
                    <table className="w-full border-collapse text-[13px]">
                      <tbody>
                        {b.rows.map((r) => (
                          <tr key={r.label} className="border-b border-line last:border-0">
                            <td className="py-1.5 text-ink-2">{r.label}</td>
                            <td className="mono py-1.5 text-right">{signed(r.value)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              ))}
            </div>
          )}
        </Panel>
      </Grid>

      <Grid className="flex flex-col">
        <Panel title="Honest markets" right={<span>Net per run, no collusion</span>}>
          <div className="grid grid-cols-2 gap-x-4 gap-y-4 px-4 pb-4 lg:grid-cols-4">
            {loading ? (
              <div className="col-span-full">
                <Skel lines={2} />
              </div>
            ) : (
              honest.map(([label, h]) => <Stat key={label} label={label} value={signed(h?.mean)} size="text-[24px]" hint={h ? `${signed(h.lo)} to ${signed(h.hi)}` : undefined} />)
            )}
          </div>
        </Panel>
      </Grid>
      {d?.meta?.note && <p className="px-1 text-xs text-ink-3">{d.meta.note}</p>}
    </Page>
  )
}
