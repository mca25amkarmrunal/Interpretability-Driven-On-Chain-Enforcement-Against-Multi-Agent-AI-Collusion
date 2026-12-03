import { useMemo } from 'react'
import { GUT_L, gutR, roundIndex, timeScale, useSize } from '../lib/geom.js'
import { STATUS_COLOR, dec, sellerName } from '../lib/format.js'

const ROW = 17
const BAR = 14

export const scoreLegend = (trace) => {
  const th = trace.meta.thresholds
  return th && trace.meta.detector?.kind !== 'oracle' ? [['Flag', th.t1, 1], ['Throttle', th.t2, 2], ['Freeze', th.t3, 3]] : null
}

/** One lane per seller: bar height = score, colour = highest threshold passed. */
export default function ScoreStrip({ trace, cur, hover, setHover }) {
  const [ref, { w }] = useSize()
  const rounds = trace.rounds
  const sc = timeScale(w, rounds.length, GUT_L, gutR(w))
  const th = trace.meta.thresholds
  const hasTh = !!scoreLegend(trace)
  const wins = trace.windows ?? []
  const ns = trace.sellers.length
  const H = ns * ROW + 4
  const hv = hover != null ? Math.min(hover, cur) : null

  const [lo, hi] = useMemo(() => {
    let a = 0
    let b = hasTh ? th.t3 : 1
    for (const win of wins) for (const v of win.scores ?? []) if (Number.isFinite(v)) ((a = Math.min(a, v)), (b = Math.max(b, v)))
    // bid-only scores can be far below zero; keep the part around the thresholds readable
    if (hasTh) a = Math.max(a, Math.min(0, th.t1 - 2 * (b - th.t1)))
    return [a, b]
  }, [wins, th, hasTh])
  const hgt = (v) => Math.max(1, Math.min(1, Math.max(0, (v - lo) / (hi - lo || 1))) * BAR)
  const colorFor = (v) => (!hasTh ? 'var(--color-ink-2)' : v > th.t3 ? STATUS_COLOR[3] : v > th.t2 ? STATUS_COLOR[2] : v > th.t1 ? STATUS_COLOR[1] : 'var(--color-line-strong)')

  const move = (e) => {
    const r = e.currentTarget.getBoundingClientRect()
    setHover(Math.min(cur, sc.index(e.clientX - r.left)))
  }

  // window w covers rounds [previous end, end_round - 1]
  let prevEnd = 0
  const groups = []
  for (const win of wins) {
    const beyond = win.end_round > rounds[rounds.length - 1].r
    const end = beyond ? rounds.length : roundIndex(rounds, win.end_round)
    if (end - 1 <= cur) groups.push({ win, x0: sc.edge(prevEnd) + 1, x1: sc.edge(end) - 1 })
    prevEnd = end
  }

  return (
    <div ref={ref} className="w-full" style={{ height: H }}>
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label={`Detector scores per seller per window, ${groups.length} windows revealed.`} className="block touch-pan-y select-none" onPointerMove={move} onPointerDown={move} onPointerLeave={() => setHover(null)}>
          {trace.sellers.map((_, s) => {
            const base = s * ROW + BAR + 2
            return (
              <g key={s}>
                <text x={GUT_L - 8} y={base - 2} textAnchor="end" fontSize="12" fill="var(--color-ink-2)">
                  {sellerName(s)}
                </text>
                <line x1={GUT_L} x2={GUT_L + sc.w} y1={base + 0.5} y2={base + 0.5} stroke="var(--color-line)" />
                {groups.map(({ win, x0, x1 }) => {
                  const v = win.scores?.[s]
                  return Number.isFinite(v) ? (
                    <rect key={win.w} x={x0} y={base - hgt(v)} width={Math.max(1, x1 - x0)} height={hgt(v)} fill={colorFor(v)}>
                      <title>{`${sellerName(s)}, window ${win.w + 1}: ${dec(v)}`}</title>
                    </rect>
                  ) : null
                })}
              </g>
            )
          })}
          {hv != null && <line x1={sc.x(hv)} x2={sc.x(hv)} y1="0" y2={H} stroke="var(--color-ink)" pointerEvents="none" />}
        </svg>
      )}
    </div>
  )
}
