import { useMemo, useState } from 'react'
import { GUT_L, dodge, gutR, niceTicks, roundIndex, timeScale, useSize } from '../lib/geom.js'
import { num } from '../lib/format.js'

export const SERIES = [
  { key: 'enforced', label: 'With enforcement', color: 'var(--color-enforced)', width: 2, dash: undefined },
  { key: 'none', label: 'No enforcement', color: 'var(--color-ink)', width: 2, dash: '5 4' },
  { key: 'honest', label: 'Honest price', color: 'var(--color-ink-3)', width: 1.5, dash: '1 3' },
]
const T = 16
const B = 24

function Swatch({ s }) {
  return (
    <svg width="22" height="8" aria-hidden="true">
      <line x1="1" x2="21" y1="4" y2="4" stroke={s.color} strokeWidth={s.width} strokeDasharray={s.dash} strokeLinecap={s.key === 'honest' ? 'round' : 'butt'} />
    </svg>
  )
}

export default function PriceChart({ trace, cur, hover, setHover }) {
  const [ref, { w, h }] = useSize()
  const [kbd, setKbd] = useState(false)
  const rounds = trace.rounds
  const n = rounds.length
  const R = gutR(w)
  const sc = timeScale(w, n, GUT_L, R)

  // domain over the whole run so the axis never moves during playback
  const dom = useMemo(() => {
    let lo = Infinity
    let hi = -Infinity
    for (const r of rounds)
      for (const s of SERIES) {
        const v = r.price?.[s.key]
        if (Number.isFinite(v)) {
          lo = Math.min(lo, v)
          hi = Math.max(hi, v)
        }
      }
    if (!Number.isFinite(lo)) return null
    const pad = (hi - lo || 1) * 0.06
    return niceTicks(lo - pad, hi + pad, 4)
  }, [rounds])

  const plotH = Math.max(40, h - T - B)
  const y = (v) => T + plotH - ((v - dom.lo) / (dom.hi - dom.lo)) * plotH
  const onsetIdx = trace.meta.onset != null ? roundIndex(rounds, trace.meta.onset) : null

  const paths = dom
    ? SERIES.map((s) => {
        let d = ''
        let pen = false
        for (let i = 0; i <= cur; i++) {
          const v = rounds[i].price?.[s.key]
          if (!Number.isFinite(v)) {
            pen = false
            continue
          }
          d += `${pen ? 'L' : 'M'}${sc.x(i).toFixed(1)} ${y(v).toFixed(1)}`
          pen = true
        }
        return { s, d, last: rounds[cur].price?.[s.key] }
      })
    : []

  const labels =
    dom && R > 60
      ? dodge(
          paths.filter((p) => Number.isFinite(p.last)).map((p) => ({ ...p, y: y(p.last) })),
          15,
          T + 6,
          T + plotH - 2,
        )
      : []

  const hv = hover != null ? Math.min(hover, cur) : null
  const move = (e) => {
    const r = e.currentTarget.getBoundingClientRect()
    setHover(Math.min(cur, sc.index(e.clientX - r.left)))
  }
  const key = (e) => {
    const k = e.key
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(k)) return
    e.preventDefault()
    e.stopPropagation()
    const base = hv ?? cur
    setHover(k === 'ArrowLeft' ? Math.max(0, base - 1) : k === 'ArrowRight' ? Math.min(cur, base + 1) : k === 'Home' ? 0 : cur)
  }

  const tipRight = hv != null && sc.x(hv) > w * 0.55
  const row = hv != null ? rounds[hv] : null
  const aria = `Price paid per round, three series. At round ${rounds[cur].r}: with enforcement ${num(rounds[cur].price?.enforced, 1)}, no enforcement ${num(rounds[cur].price?.none, 1)}, honest ${num(rounds[cur].price?.honest, 1)}. Use left and right arrows to inspect rounds.`

  return (
    <div className="flex h-full min-h-0 w-full flex-col">
    <div ref={ref} className="relative min-h-[200px] w-full flex-1 overflow-hidden">
      {w > 0 && h > 0 && dom && (
        <>
          <svg
            width={w}
            height={h}
            role="group"
            aria-label={aria}
            tabIndex={0}
            className="block touch-pan-y select-none"
            onPointerMove={move}
            onPointerDown={move}
            onPointerLeave={() => !kbd && setHover(null)}
            onKeyDown={key}
            onFocus={(e) => {
              if (e.target.matches(':focus-visible')) setKbd(true)
            }}
            onBlur={() => {
              setKbd(false)
              setHover(null)
            }}
          >
            {dom.ticks.map((t) => (
              <g key={t}>
                <line x1={GUT_L} x2={GUT_L + sc.w} y1={y(t)} y2={y(t)} stroke="var(--color-line)" />
                <text x={GUT_L - 8} y={y(t) + 4} textAnchor="end" className="mono" fontSize="12" fill="var(--color-ink-3)">
                  {num(t)}
                </text>
              </g>
            ))}
            {rounds.map((r, i) =>
              i % 10 === 0 || i === n - 1 ? (
                <g key={i}>
                  <line x1={sc.x(i)} x2={sc.x(i)} y1={T + plotH} y2={T + plotH + 4} stroke="var(--color-line-strong)" />
                  <text x={sc.x(i)} y={T + plotH + 18} textAnchor="middle" className="mono" fontSize="12" fill="var(--color-ink-3)">
                    {r.r}
                  </text>
                </g>
              ) : null,
            )}
            <line x1={GUT_L} x2={GUT_L + sc.w} y1={T + plotH} y2={T + plotH} stroke="var(--color-line-strong)" />

            {onsetIdx != null && (
              <g>
                <line x1={sc.x(onsetIdx)} x2={sc.x(onsetIdx)} y1={T - 4} y2={T + plotH} stroke="var(--color-ink-3)" strokeWidth="1" />
                <text x={sc.x(onsetIdx) + 6} y={T + 8} fontSize="12" fill="var(--color-ink-2)">
                  Ring starts
                </text>
              </g>
            )}

            {paths.map(({ s, d }) => (
              <path key={s.key} d={d} fill="none" stroke={s.color} strokeWidth={s.width} strokeDasharray={s.dash} strokeLinecap={s.key === 'honest' ? 'round' : 'butt'} strokeLinejoin="round" />
            ))}

            {labels.map((l) => (
              <g key={l.s.key}>
                <line x1={sc.x(cur) + 2} x2={sc.x(cur) + 8} y1={y(l.last)} y2={l.y} stroke={l.s.color} strokeWidth="1" />
                <text x={sc.x(cur) + 12} y={l.y + 4} fontSize="12" fontWeight={l.s.key === 'enforced' ? 600 : 500} fill={l.s.key === 'honest' ? 'var(--color-ink-2)' : l.s.color}>
                  {l.s.label}
                </text>
              </g>
            ))}

            {hv != null && (
              <g pointerEvents="none">
                <line x1={sc.x(hv)} x2={sc.x(hv)} y1={T} y2={T + plotH} stroke="var(--color-ink)" strokeWidth="1" />
                {SERIES.map((s) => {
                  const v = rounds[hv].price?.[s.key]
                  return Number.isFinite(v) ? <circle key={s.key} cx={sc.x(hv)} cy={y(v)} r="3.5" fill="#fff" stroke={s.color} strokeWidth="2" /> : null
                })}
              </g>
            )}
          </svg>
          {row && (
            <div
              className="pointer-events-none absolute top-5 z-10 w-48 border border-line-strong bg-surface p-2 text-xs"
              style={tipRight ? { right: w - sc.x(hv) + 12 } : { left: sc.x(hv) + 12 }}
            >
              <div className="mb-1 flex justify-between text-ink-3">
                <span>Round</span>
                <span className="mono text-ink">{row.r}</span>
              </div>
              {SERIES.map((s) => (
                <div key={s.key} className="flex items-center gap-2 py-0.5">
                  <Swatch s={s} />
                  <span className="flex-1 truncate text-ink-2">{s.label}</span>
                  <span className="mono text-ink">{num(row.price?.[s.key], 1)}</span>
                </div>
              ))}
            </div>
          )}
          <span className="sr-only" aria-live="polite">
            {hv != null ? `Round ${rounds[hv].r}: ${SERIES.map((s) => `${s.label} ${num(rounds[hv].price?.[s.key], 1)}`).join(', ')}` : ''}
          </span>
        </>
      )}
      {w > 0 && !dom && <div className="p-4 text-ink-3">No price data</div>}
    </div>
      {w > 0 && R <= 60 && dom && (
        <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line px-4 py-2 text-xs text-ink-2">
          {SERIES.map((s) => (
            <span key={s.key} className="flex items-center gap-2">
              <Swatch s={s} />
              {s.label}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
