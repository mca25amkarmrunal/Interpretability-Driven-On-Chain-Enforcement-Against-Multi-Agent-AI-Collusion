import { useMemo, useState } from 'react'
import { DASH, num } from '../lib/format.js'

const faultCount = (r) => Object.values(r.faults ?? {}).reduce((a, b) => a + (Number(b) || 0), 0)

function Tile({ kind, children }) {
  return (
    <span
      className="mono relative flex size-full items-center justify-center text-[15px] text-ink"
      style={{ background: kind === 'fail' ? 'var(--color-surface)' : 'var(--color-tile)', boxShadow: kind === 'fail' ? 'inset 0 0 0 3px var(--color-st-freeze)' : undefined }}
    >
      {kind === 'fault' && <span aria-hidden="true" className="absolute right-0 top-0 size-2.5 bg-ink" style={{ clipPath: 'polygon(0 0, 100% 0, 100% 100%)' }} />}
      {children}
    </span>
  )
}

export function RunLegend() {
  const items = [
    ['pass', 'Pass'],
    ['fault', 'Pass, faults injected'],
    ['fail', 'Fail'],
  ]
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-3">
      {items.map(([k, l]) => (
        <span key={k} className="flex items-center gap-2">
          <span className="size-3">
            <Tile kind={k} />
          </span>
          {l}
        </span>
      ))}
    </div>
  )
}

export default function RunGrid({ runs, labels, onOpen }) {
  const [focus, setFocus] = useState(null)
  const { rows, seeds } = useMemo(() => {
    const order = []
    const by = {}
    for (const r of runs) {
      if (!by[r.scenario]) (by[r.scenario] = {}, order.push(r.scenario))
      by[r.scenario][r.seed] = r
    }
    return { rows: order.map((s) => ({ id: s, runs: by[s] })), seeds: [...new Set(runs.map((r) => r.seed))].sort((a, b) => a - b) }
  }, [runs])
  const r = focus
  const kind = (x) => (!x.ok || !x.parity || !x.audit ? 'fail' : faultCount(x) > 0 ? 'fault' : 'pass')

  return (
    <div>
      <div className="overflow-x-auto pb-1" role="grid" aria-label="Runs by scenario and seed">
        <div className="min-w-[680px]">
          <div className="mb-1 grid items-end gap-1" style={{ gridTemplateColumns: `152px repeat(${seeds.length}, minmax(40px, 1fr))` }}>
            <span />
            {seeds.map((s) => (
              <span key={s} className="mono text-center text-xs text-ink-3">
                {s}
              </span>
            ))}
          </div>
          {rows.map((row) => (
            <div key={row.id} role="row" className="mb-1 grid items-center gap-1" style={{ gridTemplateColumns: `152px repeat(${seeds.length}, minmax(40px, 1fr))` }}>
              <span className="truncate pr-2 text-[13px] text-ink-2">{labels[row.id] ?? row.id.replace(/_/g, ' ')}</span>
              {seeds.map((s) => {
                const x = row.runs[s]
                return x ? (
                  <button
                    key={s}
                    role="gridcell"
                    className="h-10 w-full border-0 bg-transparent p-0 hover:brightness-95 [@media(pointer:coarse)]:h-11"
                    aria-label={`${labels[row.id] ?? row.id}, seed ${s}: ${kind(x) === 'fail' ? 'fail' : 'pass'}${faultCount(x) ? ', fault injected' : ''}. Open in Market`}
                    onMouseEnter={() => setFocus(x)}
                    onFocus={() => setFocus(x)}
                    onClick={() => onOpen(x)}
                  >
                    <Tile kind={kind(x)}>{x.n_actions}</Tile>
                  </button>
                ) : (
                  <span key={s} className="text-center text-ink-3">
                    {DASH}
                  </span>
                )
              })}
            </div>
          ))}
        </div>
      </div>
      <div className="mt-3 min-h-10 border-t border-line pt-2 text-[13px] text-ink-2" aria-live="polite">
        {r ? (
          <>
            <span className="text-ink">{labels[r.scenario] ?? r.scenario}, seed <span className="mono">{r.seed}</span></span>
            <span className="mx-2 text-ink-3">|</span>
            <span className="mono">{num(r.n_actions)}</span> penalties, <span className="mono">{num(r.n_appeals)}</span> appeals
            <span className="mx-2 text-ink-3">|</span>
            Faults {Object.entries(r.faults ?? {}).filter(([, v]) => v).map(([k, v]) => `${k.replace('_', ' ')} ${v}`).join(', ') || 'none'}
            <span className="mx-2 text-ink-3">|</span>
            Parity {r.parity ? 'yes' : 'no'}, audit {r.audit ? 'yes' : 'no'}
            <span className="mx-2 text-ink-3">|</span>
            <span className="mono">{num(r.wall_s, 1)} s</span>
          </>
        ) : (
          <span className="text-ink-3">Number = penalties. Select a run to replay it.</span>
        )}
      </div>
    </div>
  )
}
