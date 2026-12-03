import { useMemo } from 'react'
import { useSize } from '../lib/geom.js'
import { DASH, STATUS_COLOR, STATUS_NAME, TIER_LETTER, dec, sellerName } from '../lib/format.js'

const NR = 19
const TR = 'stroke-width 200ms ease, opacity 200ms ease, fill 200ms ease'
const rad = (d) => (d * Math.PI) / 180

/** Point on the segment from a to b, `off` px before b. */
const short = (a, b, off) => {
  const d = Math.hypot(b.x - a.x, b.y - a.y) || 1
  return { x: b.x - ((b.x - a.x) * off) / d, y: b.y - ((b.y - a.y) * off) / d }
}

export default function MarketDiagram({ trace, cur, truth, playing }) {
  const [ref, { w, h }] = useSize()
  const row = trace.rounds[cur]
  const sellers = trace.sellers
  const backups = trace.backups ?? []

  const maxFill = useMemo(() => {
    let m = 1
    for (const r of trace.rounds) for (const v of [...(r.fills ?? []), ...(r.backup_fills ?? [])]) if (Number.isFinite(v)) m = Math.max(m, v)
    return m
  }, [trace])

  const c = { x: w / 2, y: h / 2 + 4 }
  const ry = Math.max(40, h / 2 - 58)
  const rx = Math.max(60, Math.min(w / 2 - 98, ry * 1.7))
  const pos = sellers.map((_, i) => {
    const a = rad(-90 + (360 / sellers.length) * i)
    return { x: c.x + rx * Math.cos(a), y: c.y + ry * Math.sin(a) }
  })
  const bpos = backups.map((_, k) => ({ x: c.x + (k === 0 ? -1 : 1) * Math.min(w / 2 - 40, rx + 60), y: c.y + ry * 0.72 }))
  const lw = (v) => (v > 0 ? 3 + (13 * v) / maxFill : 0)

  const ring = sellers.map((s, i) => (s.ring ? i : -1)).filter((i) => i >= 0)
  const chords = []
  for (let k = 0; k < ring.length && ring.length > 1; k++) {
    if (ring.length === 2 && k === 1) break
    chords.push([ring[k], ring[(k + 1) % ring.length]])
  }
  const colluding = (i) => truth && row.truth?.[i] === true
  const anyBackup = (row.backup_fills ?? []).some((v) => v > 0)

  const link = (key, p, fill, dashed) => {
    const a = short(c, p, NR + 2)
    const on = fill > 0
    return (
      <g key={key}>
        <line x1={c.x} y1={c.y} x2={a.x} y2={a.y} stroke="var(--color-line)" strokeWidth="1" strokeDasharray={dashed ? '2 4' : undefined} />
        <line x1={c.x} y1={c.y} x2={a.x} y2={a.y} stroke="var(--color-line-strong)" style={{ strokeWidth: lw(fill), transition: TR }} opacity={on ? 1 : 0} />
        {on && playing && <line className="flow" x1={a.x} y1={a.y} x2={c.x} y2={c.y} stroke="var(--color-ink)" strokeWidth="2" strokeDasharray="4 14" />}
      </g>
    )
  }

  const aria = `Market diagram, round ${row.r}. ${sellers.map((_, i) => `${sellerName(i)}: ${STATUS_NAME[row.status?.[i] ?? 0]}, ${row.fills?.[i] ?? 0} units`).join('; ')}.`

  return (
    <div ref={ref} className="h-full min-h-[250px] w-full overflow-hidden">
      {w > 0 && h > 0 && (
        <svg width={w} height={h} role="img" aria-label={aria} className="block">
          {chords.map(([a, b]) => {
            const p = short(pos[b], pos[a], NR + 3)
            const q = short(pos[a], pos[b], NR + 3)
            return <line key={`c${a}-${b}`} x1={p.x} y1={p.y} x2={q.x} y2={q.y} stroke="var(--color-ink)" strokeWidth="1.5" strokeDasharray="5 4" style={{ transition: TR }} opacity={colluding(a) && colluding(b) ? 1 : 0} />
          })}
          {sellers.map((_, i) => link(`l${i}`, pos[i], row.fills?.[i] ?? 0))}
          {backups.map((_, k) => link(`b${k}`, bpos[k], row.backup_fills?.[k] ?? 0, true))}

          <rect x={c.x - 38} y={c.y - 23} width="76" height="46" rx="2" fill="var(--color-ink)" />
          <text x={c.x} y={c.y - 6} textAnchor="middle" fontSize="12" fill="#c9d1da">
            Buyer pays
          </text>
          <text x={c.x} y={c.y + 14} textAnchor="middle" fontSize="18" fontWeight="500" className="mono" fill="#fff">
            {dec(row.price?.enforced, 1)}
          </text>

          {sellers.map((_, i) => {
            const st = row.status?.[i] ?? 0
            const p = pos[i]
            const up = p.y < c.y - ry * 0.5
            const side = Math.abs(p.x - c.x) > rx * 0.9
            const lx = side ? p.x + Math.sign(p.x - c.x) * (NR + 8) : p.x
            const anchor = !side ? 'middle' : p.x > c.x ? 'start' : 'end'
            const bid = row.bids?.[i]
            return (
              <g key={`s${i}`}>
                <circle cx={p.x} cy={p.y} r={NR} fill={STATUS_COLOR[st]} stroke="var(--color-ink)" strokeWidth="1.5" style={{ transition: TR }} />
                {st > 0 && (
                  <text x={p.x} y={p.y + 5} textAnchor="middle" fontSize="15" fontWeight="500" className="mono" fill={st === 3 ? '#fff' : 'var(--color-ink)'}>
                    {TIER_LETTER[st]}
                  </text>
                )}
                <text x={lx} y={side ? p.y - 2 : up ? p.y - NR - 22 : p.y + NR + 16} textAnchor={anchor} fontSize="13" fontWeight="500" fill="var(--color-ink)" stroke="var(--color-surface)" strokeWidth="3" paintOrder="stroke">
                  {sellerName(i)}
                </text>
                <text x={lx} y={side ? p.y + 14 : up ? p.y - NR - 7 : p.y + NR + 31} textAnchor={anchor} fontSize="12" className="mono" fill="var(--color-ink-2)" stroke="var(--color-surface)" strokeWidth="3" paintOrder="stroke">
                  {st === 3 ? 'frozen' : Number.isFinite(bid) ? `bid ${dec(bid, 1)}` : DASH}
                </text>
              </g>
            )
          })}
          {backups.map((b, k) => {
            const p = bpos[k]
            const on = row.backup_fills?.[k] > 0
            return (
              <g key={`n${k}`} opacity={on || anyBackup ? 1 : 0.75}>
                <rect x={p.x - 13} y={p.y - 13} width="26" height="26" rx="2" fill={on ? 'var(--color-ink-2)' : 'var(--color-surface)'} stroke="var(--color-ink)" strokeWidth="1.5" strokeDasharray={on ? undefined : '3 3'} style={{ transition: TR }} />
                <text x={p.x} y={p.y + 30} textAnchor="middle" fontSize="12" fill="var(--color-ink-2)" stroke="var(--color-surface)" strokeWidth="3" paintOrder="stroke">
                  {b.label ?? `Backup ${k + 1}`}
                </text>
              </g>
            )
          })}
        </svg>
      )}
    </div>
  )
}
