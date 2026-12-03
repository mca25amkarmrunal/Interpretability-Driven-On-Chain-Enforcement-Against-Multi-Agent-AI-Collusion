import { STATUS_COLOR, TIER_LETTER, STATUS_NAME } from '../lib/format.js'

export function Panel({ title, right, children, className = '', bodyClass = '', as: Tag = 'section' }) {
  return (
    <Tag className={`flex min-h-0 min-w-0 flex-col bg-surface ${className}`}>
      {(title || right) && (
        <div className="flex h-10 shrink-0 items-center justify-between gap-3 px-4">
          <h2 className="text-[13px] font-medium text-ink">{title}</h2>
          {right && <div className="flex items-center gap-3 text-xs text-ink-3">{right}</div>}
        </div>
      )}
      <div className={`min-h-0 min-w-0 flex-1 ${bodyClass}`}>{children}</div>
    </Tag>
  )
}

/** Hairline-divided group of panels. */
export function Grid({ className = '', children }) {
  return <div className={`min-w-0 gap-px border border-line bg-line ${className}`}>{children}</div>
}

export function Skel({ lines = 3, className = '' }) {
  return (
    <div className={`flex flex-col gap-2 ${className}`} aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} className="skel skel-pulse h-3" style={{ width: `${92 - ((i * 17) % 38)}%` }} />
      ))}
    </div>
  )
}

export function ErrorState({ message, onRetry, className = '' }) {
  return (
    <div role="alert" className={`flex flex-col items-start gap-3 p-4 ${className}`}>
      <div>
        <div className="text-[15px] font-medium text-ink">Could not load</div>
        <div className="mt-1 break-words text-[13px] text-ink-2">{message}</div>
      </div>
      {onRetry && (
        <button className="btn" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  )
}

export function Empty({ title, hint, className = '' }) {
  return (
    <div className={`flex h-full min-h-24 flex-col items-start justify-center gap-1 p-4 ${className}`}>
      <div className="text-[15px] font-medium text-ink">{title}</div>
      {hint && <div className="text-[13px] text-ink-3">{hint}</div>}
    </div>
  )
}

export function Seg({ value, options, onChange, label, className = '' }) {
  return (
    <div className={`seg ${className}`} role="group" aria-label={label}>
      {options.map((o) => (
        <button key={String(o.value)} type="button" aria-pressed={o.value === value} onClick={() => onChange(o.value)} disabled={o.disabled}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Check({ checked, onChange, children }) {
  return (
    <label className="inline-flex min-h-8 cursor-pointer items-center gap-2 text-[13px] text-ink-2">
      <input type="checkbox" className="size-4 accent-ink" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {children}
    </label>
  )
}

export function Field({ label, children, className = '' }) {
  return (
    <label className={`flex min-w-0 flex-col gap-1 ${className}`}>
      <span className="label">{label}</span>
      {children}
    </label>
  )
}

export function Stat({ label, value, size = 'text-[36px]', hint }) {
  return (
    <div className="min-w-0">
      <div className="label">{label}</div>
      <div className={`mono ${size} font-medium leading-tight text-ink`}>{value}</div>
      {hint && <div className="label">{hint}</div>}
    </div>
  )
}

export function Chip({ status, className = '' }) {
  const letter = TIER_LETTER[status]
  if (!letter) return <span className="text-ink-3">{'–'}</span>
  return (
    <span
      title={STATUS_NAME[status]}
      className={`mono inline-flex size-5 items-center justify-center rounded-sm text-xs font-medium ${className}`}
      style={{ background: STATUS_COLOR[status], color: status === 3 ? '#fff' : 'var(--color-ink)' }}
    >
      {letter}
    </span>
  )
}

export const selectCls =
  'h-8 w-full min-w-0 rounded-sm border border-line-strong bg-surface px-2 text-[13px] text-ink disabled:bg-bg disabled:text-ink-3'

export function Page({ children }) {
  return <div className="mx-auto flex w-full max-w-[1920px] flex-col gap-2 p-4">{children}</div>
}
