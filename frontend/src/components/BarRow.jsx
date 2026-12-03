import { DASH } from '../lib/format.js'

/** Horizontal bars from zero. rows: [{label, value, lo?, hi?, text, sub?}]. tone: 'ink' | 'net' (blue gain, ink loss). */
export default function BarRow({ rows, tone = 'ink', labelW = 132, valueW = 112, ariaLabel, domain }) {
  const vals = rows.flatMap((r) => [r.value, r.lo, r.hi].filter(Number.isFinite))
  const lo = domain ? domain[0] : Math.min(0, ...vals)
  const hi = domain ? domain[1] : Math.max(0, ...vals)
  const span = hi - lo || 1
  const pct = (v) => ((v - lo) / span) * 100
  const zero = pct(0)
  return (
    <ul className="m-0 list-none p-0" aria-label={ariaLabel}>
      {rows.map((r, i) => {
        const ok = Number.isFinite(r.value)
        const a = ok ? Math.min(zero, pct(r.value)) : 0
        const b = ok ? Math.max(zero, pct(r.value)) : 0
        const color = tone === 'net' ? (r.value >= 0 ? 'var(--color-enforced)' : 'var(--color-ink)') : 'var(--color-ink)'
        return (
          <li key={i} className="grid items-center gap-x-3 py-1" style={{ gridTemplateColumns: `${labelW}px minmax(0,1fr) ${valueW}px` }}>
            <span className="truncate text-[13px] text-ink-2">{r.label}</span>
            <span className="relative block h-5">
              {ok && <span className="absolute top-[3px] h-3.5" style={{ left: `${a}%`, width: `${Math.max(0.4, b - a)}%`, background: color }} />}
              {ok && Number.isFinite(r.lo) && Number.isFinite(r.hi) && (
                <span className="absolute top-[9px] h-px bg-ink-3" style={{ left: `${pct(r.lo)}%`, width: `${pct(r.hi) - pct(r.lo)}%` }}>
                  <span className="absolute -left-px -top-[3px] h-[7px] w-px bg-ink-3" />
                  <span className="absolute -right-px -top-[3px] h-[7px] w-px bg-ink-3" />
                </span>
              )}
              {lo < 0 && <span className="absolute top-0 h-5 w-px bg-ink" style={{ left: `${zero}%` }} />}
              {lo >= 0 && <span className="absolute top-0 h-5 w-px bg-line-strong" style={{ left: 0 }} />}
            </span>
            <span className="mono text-right text-[13px] text-ink">{r.text ?? DASH}</span>
          </li>
        )
      })}
    </ul>
  )
}
