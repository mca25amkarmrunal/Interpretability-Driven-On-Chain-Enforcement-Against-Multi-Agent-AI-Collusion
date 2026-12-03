import { useEffect, useLayoutEffect, useRef, useState, useCallback } from 'react'

/** Round-number ticks covering [min, max]. */
export function niceTicks(min, max, count = 5) {
  if (!(max > min)) return { ticks: [min], lo: min - 1, hi: min + 1 }
  const raw = (max - min) / Math.max(1, count)
  const mag = 10 ** Math.floor(Math.log10(raw))
  const f = raw / mag
  const step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * mag
  const lo = Math.floor(min / step) * step
  const hi = Math.ceil(max / step) * step
  const ticks = []
  for (let v = lo; v <= hi + step / 1e6; v += step) ticks.push(Math.abs(v) < step / 1e6 ? 0 : v)
  return { ticks, lo, hi }
}

/** Push label y positions apart (min gap) while keeping them in [lo, hi]. */
export function dodge(items, gap, lo, hi) {
  const s = [...items].sort((a, b) => a.y - b.y).map((d) => ({ ...d }))
  for (let i = 0; i < s.length; i++) s[i].y = Math.max(s[i].y, i === 0 ? lo : s[i - 1].y + gap)
  for (let i = s.length - 1; i >= 0; i--) s[i].y = Math.min(s[i].y, i === s.length - 1 ? hi : s[i + 1].y - gap)
  return s
}

/** Shared x geometry: n cells across the plot area. All time charts use this. */
export function timeScale(width, n, left, right) {
  const w = Math.max(10, width - left - right)
  const cw = w / n
  return { left, right, w, cw, n, x: (i) => left + (i + 0.5) * cw, edge: (i) => left + i * cw, index: (px) => Math.max(0, Math.min(n - 1, Math.floor((px - left) / cw))) }
}

export function useSize() {
  const ref = useRef(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const read = () => setSize((s) => (s.w === el.clientWidth && s.h === el.clientHeight ? s : { w: el.clientWidth, h: el.clientHeight }))
    read()
    const ro = new ResizeObserver(read)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, size]
}

export function useReducedMotion() {
  const [r, setR] = useState(() => typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches)
  useEffect(() => {
    const m = matchMedia('(prefers-reduced-motion: reduce)')
    const f = () => setR(m.matches)
    m.addEventListener('change', f)
    return () => m.removeEventListener('change', f)
  }, [])
  return r
}

/** Load once per dependency change; reload() retries. */
export function useAsync(fn, deps) {
  const [state, setState] = useState({ status: 'loading', data: null, error: null })
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let off = false
    setState((s) => ({ status: 'loading', data: s.data, error: null }))
    fn().then(
      (data) => !off && setState({ status: 'ready', data, error: null }),
      (e) => !off && setState({ status: 'error', data: null, error: e.message }),
    )
    return () => {
      off = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick])
  const reload = useCallback(() => setTick((t) => t + 1), [])
  return { ...state, reload }
}

export const GUT_L = 64
export const gutR = (w) => (w >= 640 ? 124 : 12)

/** Index of the first rounds[] entry whose r >= round (or the last one). */
export function roundIndex(rounds, r) {
  const i = rounds.findIndex((x) => x.r >= r)
  return i < 0 ? rounds.length - 1 : i
}
