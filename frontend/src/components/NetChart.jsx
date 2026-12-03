import { useState } from 'react'
import { niceTicks, dodge, useSize } from '../lib/geom.js'
import { DASH, MINUS, kilo } from '../lib/format.js'

const L = 64
const T = 32
const B = 40
const SLOT = 56

export const NET_SERIES = [
  { standby: 0, label: 'No backups', color: 'var(--color-enforced)' },
  { standby: 2, label: '2 backups', color: 'var(--color-second)' },
]

export const tickK = (v) => {
  if (v === 0) return '0'
  const n = Math.abs(v) / 1000
  return `${v < 0 ? MINUS : '+'}${Number.isInteger(n) ? n : n.toFixed(1)}k`
}

const fin = (v) => Number.isFinite(v)

/** series: [{standby, label, color, data:{points,heuristic,oracle}}] */
export default function NetChart({ series, ariaLabel, height = 300 }) {
  const [ref, { w }] = useSize()
  const [hover, setHover] = useState(null)
  const live = series.filter((s) => s.data)
  const pts = live[0]?.data.points ?? []
  const n = pts.length
  const narrow = w < 520
  const R = narrow ? 8 : 12
  const slots = SLOT * 2
  const lab = narrow ? 0 : 76
  const pw = Math.max(40, w - L - R - slots - 16 - lab)
  const padX = 16
  const a0 = pts[0]?.auroc ?? 0
  const a1 = pts[n - 1]?.auroc ?? 1
  const xi = (i) => L + padX + ((pts[i].auroc - a0) / (a1 - a0 || 1)) * (pw - 2 * padX)
  const slotX = (k, si) => L + pw + lab + 16 + SLOT * k + SLOT / 2 + (si - 0.5) * 14

  let lo = 0
  let hi = 0
  for (const s of live) {
    for (const p of s.data.points) [p.lo, p.hi, p.mean].forEach((v) => fin(v) && ((lo = Math.min(lo, v)), (hi = Math.max(hi, v))))
    for (const k of ['heuristic', 'oracle']) {
      const d = s.data[k]
      if (d) [d.lo, d.hi, d.mean].forEach((v) => fin(v) && ((lo = Math.min(lo, v)), (hi = Math.max(hi, v))))
    }
  }
  const dom = niceTicks(lo, hi, 4)
  const ph = height - T - B
  const y = (v) => T + ph - ((v - dom.lo) / (dom.hi - dom.lo)) * ph

  const move = (e) => {
    const r = e.currentTarget.getBoundingClientRect()
    const px = e.clientX - r.left
    let best = 0
    for (let i = 0; i < n; i++) if (Math.abs(xi(i) - px) < Math.abs(xi(best) - px)) best = i
    setHover(px > L + pw ? null : best)
  }
  const key = (e) => {
    if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return
    e.preventDefault()
    setHover((h) => Math.max(0, Math.min(n - 1, (h ?? (e.key === 'ArrowRight' ? -1 : n)) + (e.key === 'ArrowRight' ? 1 : -1))))
  }

  const lastMeans = live.map((s) => s.data.points[n - 1].mean)
  const ends = dodge(
    live.map((s, i) => ({ s, y: y(lastMeans[i]) + 4 })),
    15,
    T + 8,
    T + ph - 2,
  )

  return (
    <div ref={ref} className="relative w-full" style={{ height }}>
      {w > 0 && n > 0 && (
        <>
          <svg width={w} height={height} role="group" aria-label={ariaLabel} tabIndex={0} className="block select-none" onPointerMove={move} onPointerDown={move} onPointerLeave={() => setHover(null)} onKeyDown={key} onBlur={() => setHover(null)}>
            {dom.ticks.map((t) => (
              <g key={t}>
                <line x1={L} x2={L + pw + lab + slots + 16} y1={y(t)} y2={y(t)} stroke="var(--color-line)" />
                <text x={L - 8} y={y(t) + 4} textAnchor="end" fontSize="12" className="mono" fill="var(--color-ink-3)">
                  {tickK(t)}
                </text>
              </g>
            ))}
            <text x="8" y={T - 8} fontSize="12" fill="var(--color-ink-2)">
              Helps
            </text>
            <text x="8" y={T + ph + 20} fontSize="12" fill="var(--color-ink-2)">
              Hurts
            </text>
            <line x1={L} x2={L + pw + lab + slots + 16} y1={y(0)} y2={y(0)} stroke="var(--color-ink)" strokeWidth="1.5" />
            <line x1={L + pw + lab + 8} x2={L + pw + lab + 8} y1={T} y2={T + ph} stroke="var(--color-line-strong)" />

            {pts.map((p, i) => (
              <text key={i} opacity={i === n - 2 && xi(n - 1) - xi(i) < 28 ? 0 : 1} x={xi(i)} y={T + ph + 20} textAnchor="middle" fontSize="12" className="mono" fill="var(--color-ink-3)">
                {String(p.auroc).replace(/^0/, '')}
              </text>
            ))}
            <text x={L + padX} y={T + ph + 36} fontSize="12" fill="var(--color-ink-3)">
              AUROC
            </text>
            <text x={slotX(0, 0.5)} y={T + ph + 20} textAnchor="middle" fontSize="12" fill="var(--color-ink-3)">
              Bid-only
            </text>
            <text x={slotX(1, 0.5)} y={T + ph + 20} textAnchor="middle" fontSize="12" fill="var(--color-ink-3)">
              Perfect
            </text>

            {live.map((s) => {
              const P = s.data.points
              const band = `${P.map((p, i) => `${i ? 'L' : 'M'}${xi(i)} ${y(p.hi)}`).join('')}${[...P].reverse().map((p, i) => `L${xi(n - 1 - i)} ${y(p.lo)}`).join('')}Z`
              return (
                <g key={s.standby}>
                  <path d={band} fill={s.color} opacity="0.14" />
                  <path d={P.map((p, i) => `${i ? 'L' : 'M'}${xi(i)} ${y(p.mean)}`).join('')} fill="none" stroke={s.color} strokeWidth="2" strokeLinejoin="round" />
                  {P.map((p, i) => (
                    <circle key={i} cx={xi(i)} cy={y(p.mean)} r="2.5" fill={s.color} />
                  ))}
                </g>
              )
            })}

            {live.map((s, si) => {
              const h = s.data.heuristic
              const o = s.data.oracle
              return (
                <g key={`m${s.standby}`}>
                  {h && fin(h.mean) && (
                    <g>
                      <line x1={slotX(0, si)} x2={slotX(0, si)} y1={y(h.lo)} y2={y(h.hi)} stroke={s.color} />
                      <line x1={slotX(0, si) - 6} x2={slotX(0, si) + 6} y1={y(h.mean)} y2={y(h.mean)} stroke={s.color} strokeWidth="3" />
                    </g>
                  )}
                  {o && fin(o.mean) && (
                    <g>
                      <line x1={slotX(1, si)} x2={slotX(1, si)} y1={y(o.lo)} y2={y(o.hi)} stroke={s.color} />
                      <circle cx={slotX(1, si)} cy={y(o.mean)} r="4.5" fill="var(--color-surface)" stroke={s.color} strokeWidth="2" />
                    </g>
                  )}
                </g>
              )
            })}

            {!narrow &&
              ends.map((e) => (
                <text key={e.s.standby} x={xi(n - 1) + 10} y={e.y} textAnchor="start" fontSize="12" fontWeight="500" fill={e.s.color} stroke="var(--color-surface)" strokeWidth="3" paintOrder="stroke">
                  {e.s.label}
                </text>
              ))}

            {hover != null && <line x1={xi(hover)} x2={xi(hover)} y1={T} y2={T + ph} stroke="var(--color-ink)" pointerEvents="none" />}
          </svg>
          {hover != null && (
            <div className="pointer-events-none absolute top-6 z-10 w-52 border border-line-strong bg-surface p-2 text-xs" style={xi(hover) > w * 0.5 ? { right: w - xi(hover) + 10 } : { left: xi(hover) + 10 }}>
              <div className="mb-1 flex justify-between text-ink-3">
                <span>AUROC</span>
                <span className="mono text-ink">{pts[hover].auroc}</span>
              </div>
              {live.map((s) => {
                const p = s.data.points[hover]
                return (
                  <div key={s.standby} className="py-0.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-2 text-ink-2">
                        <span className="inline-block h-0.5 w-4" style={{ background: s.color }} />
                        {s.label}
                      </span>
                      <span className="mono text-ink">{kilo(p.mean)}</span>
                    </div>
                    <div className="mono pl-6 text-ink-3">
                      {kilo(p.lo)} to {kilo(p.hi)}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
          <span className="sr-only" aria-live="polite">
            {hover != null ? `AUROC ${pts[hover].auroc}: ${live.map((s) => `${s.label} ${kilo(s.data.points[hover].mean)}`).join(', ')}` : ''}
          </span>
        </>
      )}
      {w > 0 && n === 0 && <div className="p-4 text-ink-3">{DASH}</div>}
    </div>
  )
}
