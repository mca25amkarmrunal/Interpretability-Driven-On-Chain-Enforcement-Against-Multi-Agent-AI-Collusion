import { niceTicks, useSize } from '../lib/geom.js'
import { num } from '../lib/format.js'

const L = 48
const R = 16
const T = 28
const B = 28

export default function Histogram({ bins, p50, p95, unit = 'ms', height = 200, ariaLabel }) {
  const [ref, { w }] = useSize()
  const x0 = bins[0]?.x0 ?? 0
  const x1 = bins[bins.length - 1]?.x1 ?? 1
  const pw = Math.max(20, w - L - R)
  const ph = height - T - B
  const maxN = Math.max(1, ...bins.map((b) => b.n))
  const yt = niceTicks(0, maxN, 3)
  const x = (v) => L + ((v - x0) / (x1 - x0)) * pw
  const y = (v) => T + ph - (v / yt.hi) * ph
  const xt = niceTicks(x0, x1, Math.max(3, Math.floor(pw / 80))).ticks.filter((t) => t >= x0 && t <= x1)
  return (
    <div ref={ref} className="w-full" style={{ height }}>
      {w > 0 && (
        <svg width={w} height={height} role="img" aria-label={ariaLabel} className="block">
          {yt.ticks.map((t) => (
            <g key={t}>
              <line x1={L} x2={L + pw} y1={y(t)} y2={y(t)} stroke="var(--color-line)" />
              <text x={L - 8} y={y(t) + 4} textAnchor="end" fontSize="12" className="mono" fill="var(--color-ink-3)">
                {num(t)}
              </text>
            </g>
          ))}
          {bins.map((b, i) => (
            <rect key={i} x={x(b.x0) + 1} y={y(b.n)} width={Math.max(1, x(b.x1) - x(b.x0) - 2)} height={Math.max(0, T + ph - y(b.n))} fill="var(--color-ink)">
              <title>{`${num(b.x0, 1)} to ${num(b.x1, 1)} ${unit}: ${num(b.n)}`}</title>
            </rect>
          ))}
          <line x1={L} x2={L + pw} y1={T + ph} y2={T + ph} stroke="var(--color-line-strong)" />
          {xt.map((t) => (
            <text key={t} x={x(t)} y={T + ph + 18} textAnchor="middle" fontSize="12" className="mono" fill="var(--color-ink-3)">
              {num(t)}
            </text>
          ))}
          {[
            { v: p50, l: 'p50', end: true },
            { v: p95, l: 'p95', end: false },
          ].map(
            (m) =>
              Number.isFinite(m.v) && (
                <g key={m.l}>
                  <line x1={x(m.v)} x2={x(m.v)} y1={T} y2={T + ph} stroke="var(--color-enforced)" strokeWidth="1.5" strokeDasharray="4 3" />
                  <text x={x(m.v) + (m.end ? -6 : 6)} y={T - 10} textAnchor={m.end ? 'end' : 'start'} fontSize="12" className="mono" fill="var(--color-enforced)" stroke="var(--color-surface)" strokeWidth="3" paintOrder="stroke">
                    {m.l} {num(m.v, 1)}
                  </text>
                </g>
              ),
          )}
        </svg>
      )}
    </div>
  )
}
