export const MINUS = '−'
export const DASH = '–'

const ok = (v) => typeof v === 'number' && Number.isFinite(v)

/** 1,234.5 with a real minus sign; null or NaN gives an en dash. */
export function num(v, d = 0) {
  if (!ok(v)) return DASH
  const s = Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })
  return (v < 0 && Number(s.replace(/,/g, '')) !== 0 ? MINUS : '') + s
}

/** Explicit sign: +1,234 / minus 1,234 / 0. */
export function signed(v, d = 0) {
  if (!ok(v)) return DASH
  const s = num(v, d)
  if (s === '0' || Number(s.replace(/[,−]/g, '')) === 0) return s.replace(MINUS, '')
  return v > 0 ? `+${s}` : s
}

/** Signed value in thousands: +12.3k. */
export function kilo(v, d = 1) {
  if (!ok(v)) return DASH
  const n = Math.abs(v) / 1000
  const s = n.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })
  if (Number(s.replace(/,/g, '')) === 0) return `0${'k'}`
  return `${v < 0 ? MINUS : '+'}${s}k`
}

export const kiloPlain = (v) => {
  if (!ok(v)) return DASH
  if (v === 0) return '0'
  const n = Math.abs(v) / 1000
  const s = Number.isInteger(n) ? String(n) : n.toFixed(1)
  return `${v < 0 ? MINUS : ''}${s}k`
}

export const dec = (v, d = 2) => num(v, d)
export const text = (v) => (v === null || v === undefined || v === '' || (typeof v === 'number' && !Number.isFinite(v)) ? DASH : String(v))

export function shortHash(h, a = 6, b = 4) {
  if (!h || typeof h !== 'string') return DASH
  return h.length <= a + b + 1 ? h : `${h.slice(0, a)}…${h.slice(-b)}`
}

export const TIER_LETTER = { 1: 'F', 2: 'T', 3: 'Z' }
export const TIER_NAME = { 1: 'Flag', 2: 'Throttle', 3: 'Freeze' }
export const STATUS_COLOR = ['var(--color-st-active)', 'var(--color-st-flag)', 'var(--color-st-throttle)', 'var(--color-st-freeze)']
export const STATUS_NAME = ['Active', 'Flag', 'Throttle', 'Freeze']
export const sellerName = (i) => `Seller ${i + 1}`
