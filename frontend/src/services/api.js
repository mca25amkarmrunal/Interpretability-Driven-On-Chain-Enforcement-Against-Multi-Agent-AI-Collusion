// Single service layer: REST + WebSocket (with reconnect backoff). No mock mode.

// Static build (VITE_STATIC=1): answers come from files saved by tools/export_static.py, no backend.
export const STATIC = import.meta.env.VITE_STATIC === '1'

const NOT_SAVED = 'This online version shows saved results only. Run the project locally for new runs.'

function snapshotName(path, options) {
  if (path !== '/api/lab/simulate') return path.replace(/^\/api\/(lab\/)?/, '').replaceAll('/', '-')
  const b = JSON.parse(options.body)
  const preset =
    b.detector.kind === 'replay' && b.detector.rho === 0.5 && b.detector.second === 'text' &&
    b.outside_price === 150 && !b.appeals && b.seed === 1 && !b.on_chain
  if (!preset) throw new Error(NOT_SAVED)
  return `sim-${b.scenario}-${b.detector.pos}-${b.standby}`
}

async function request(path, options) {
  if (STATIC) {
    const res = await fetch(`/snapshot/${snapshotName(path, options)}.json`)
    if (!res.ok || !res.headers.get('content-type')?.includes('json')) throw new Error(NOT_SAVED)
    return res.json()
  }
  let res
  try {
    res = await fetch(path, options)
  } catch {
    throw new Error('Backend unreachable')
  }
  if (!res.ok) {
    let detail = ''
    try {
      const body = await res.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? '')
    } catch {
      /* body not JSON */
    }
    const err = new Error(detail || `HTTP ${res.status}`)
    err.status = res.status
    throw err
  }
  return res.json()
}

const post = (path, body) =>
  request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })

export const getHealth = () => request('/api/health')
export const getRuns = () => request('/api/runs')
export const getRun = (dataset, runId) =>
  request(`/api/runs/${encodeURIComponent(dataset)}/${encodeURIComponent(runId)}`)

export const getScenarios = () => request('/api/lab/scenarios')
export const getRecorded = (scenario, seed) =>
  request(`/api/lab/recorded/${encodeURIComponent(scenario)}/${encodeURIComponent(seed)}`)
export const simulate = (params) => post('/api/lab/simulate', params)
export const verify = (record) => post('/api/lab/verify', { record })
export const getFindings = () => request('/api/lab/findings')
export const getReal = () => request('/api/lab/real')
export const getChain = () => request('/api/lab/chain')
export const getPilots = () => request('/api/lab/pilots')

/**
 * Open the live socket. onStatus(boolean) reports connected/disconnected,
 * onMessage(obj) receives parsed events. Returns a close() function.
 */
export function connectSocket({ onStatus, onMessage }) {
  if (STATIC) return () => {}
  let ws = null
  let timer = null
  let attempt = 0
  let closed = false

  const open = () => {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    ws = new WebSocket(`${proto}://${location.host}/api/ws`)
    ws.onopen = () => {
      attempt = 0
      onStatus(true)
    }
    ws.onmessage = (e) => {
      try {
        onMessage(JSON.parse(e.data))
      } catch {
        /* ignore malformed frames */
      }
    }
    ws.onclose = () => {
      if (closed) return
      onStatus(false)
      const delay = Math.min(1000 * 2 ** attempt, 15000)
      attempt += 1
      timer = setTimeout(open, delay)
    }
    ws.onerror = () => ws.close()
  }
  open()

  return () => {
    closed = true
    clearTimeout(timer)
    if (ws) ws.close()
  }
}
