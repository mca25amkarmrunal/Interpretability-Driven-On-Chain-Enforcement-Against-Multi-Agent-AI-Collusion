import { GUT_L, gutR, timeScale, useSize } from '../lib/geom.js'
import { STATUS_COLOR, STATUS_NAME, TIER_LETTER, sellerName } from '../lib/format.js'

const LANE = 22
const CELL_Y = 1
const CELL_H = 14
const TRI_Y = 17

export const LANES_H = (n) => n * LANE + 2

export default function StatusLanes({ trace, cur, hover, setHover, truth }) {
  const [ref, { w }] = useSize()
  const rounds = trace.rounds
  const n = rounds.length
  const sc = timeScale(w, n, GUT_L, gutR(w))
  const ns = trace.sellers.length
  const hv = hover != null ? Math.min(hover, cur) : null

  const cells = []
  const wrong = []
  const letters = []
  const tris = []
  for (let s = 0; s < ns; s++) {
    let prev = 0
    for (let i = 0; i <= cur; i++) {
      const st = rounds[i].status?.[s] ?? 0
      const x = sc.edge(i)
      const wrongful = st > 0 && rounds[i].truth?.[s] === false
      if (wrongful) {
        const last = wrong[wrong.length - 1]
        if (last && last.s === s && last.end === i - 1) ((last.n += 1), (last.end = i))
        else wrong.push({ k: `${s}-${i}`, s, x, y: s * LANE + CELL_Y, n: 1, end: i })
      }
      cells.push({ k: `${s}-${i}`, x, y: s * LANE + CELL_Y, st, wrongful })
      if (st > 0 && st !== prev && (sc.cw >= 6 || (rounds[i + 1]?.status?.[s] === st && i < cur && sc.cw >= 4))) letters.push({ k: `${s}-${i}`, x: x + 2, y: s * LANE + CELL_Y + 12, st })
      prev = st
      if (truth && rounds[i].truth?.[s]) tris.push({ k: `${s}-${i}`, x, y: s * LANE + TRI_Y })
    }
  }
  const move = (e) => {
    const r = e.currentTarget.getBoundingClientRect()
    setHover(Math.min(cur, sc.index(e.clientX - r.left)))
  }
  const summary = `Status per seller per round up to round ${rounds[cur].r}. ${trace.sellers
    .map((sl, s) => `${sellerName(s)}: ${STATUS_NAME[rounds[cur].status?.[s] ?? 0]}`)
    .join(', ')}.`

  return (
    <div ref={ref} className="w-full" style={{ height: LANES_H(ns) }}>
      {w > 0 && (
        <svg width={w} height={LANES_H(ns)} role="img" aria-label={summary} className="block touch-pan-y select-none" onPointerMove={move} onPointerDown={move} onPointerLeave={() => setHover(null)}>
          {trace.sellers.map((sl, s) => (
            <g key={s}>
              <text x={GUT_L - 8} y={s * LANE + 13} textAnchor="end" fontSize="12" fill="var(--color-ink-2)">
                {sellerName(s)}
              </text>
              <rect x={GUT_L} y={s * LANE + CELL_Y} width={sc.w} height={CELL_H} fill="var(--color-bg)" />
            </g>
          ))}
          {cells.map((c) => (
            <rect key={c.k} x={c.x} y={c.y} width={sc.cw + 0.5} height={CELL_H} fill={STATUS_COLOR[c.st]} shapeRendering="crispEdges" />
          ))}
          {wrong.map((r) => (
            <rect key={`w${r.k}`} x={r.x + 1} y={r.y + 1} width={Math.max(1, r.n * sc.cw - 2)} height={CELL_H - 2} fill="none" stroke="var(--color-ink)" strokeWidth="2" />
          ))}
          {letters.map((l) => (
            <text key={l.k} x={l.x} y={l.y} fontSize="12" fontWeight="500" className="mono" fill={l.st === 3 ? '#fff' : 'var(--color-ink)'} pointerEvents="none">
              {TIER_LETTER[l.st]}
            </text>
          ))}
          {tris.map((t) => (
            <rect key={t.k} x={t.x} y={t.y + 1} width={sc.cw + 0.5} height="2" fill="var(--color-ink)" shapeRendering="crispEdges" />
          ))}
          {hv != null && <line x1={sc.x(hv)} x2={sc.x(hv)} y1="0" y2={LANES_H(ns)} stroke="var(--color-ink)" pointerEvents="none" />}
        </svg>
      )}
    </div>
  )
}

export function LanesLegend({ truth }) {
  return (
    <>
      {[1, 2, 3].map((s) => (
        <span key={s} className="flex items-center gap-1">
          <span className="mono inline-flex size-4 items-center justify-center text-[12px] leading-none" style={{ background: STATUS_COLOR[s], color: s === 3 ? '#fff' : 'var(--color-ink)' }}>
            {TIER_LETTER[s]}
          </span>
          {STATUS_NAME[s]}
        </span>
      ))}
      <span className="hidden items-center gap-1 sm:flex">
        <span className="inline-block size-4 border-2 border-ink" />
        Wrongful
      </span>
      {truth && (
        <span className="flex items-center gap-1">
          <span className="inline-block h-0.5 w-4 bg-ink" />
          Colluding
        </span>
      )}
    </>
  )
}
