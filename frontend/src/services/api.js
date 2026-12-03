// Single service layer: REST + WebSocket (with reconnect backoff). No mock mode.

async function request(path, options) {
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
