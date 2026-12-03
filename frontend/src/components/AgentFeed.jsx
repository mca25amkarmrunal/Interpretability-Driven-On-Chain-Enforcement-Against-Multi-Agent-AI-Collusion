import { useEffect, useMemo, useRef, useState } from 'react'
import { getRun, getRuns } from '../services/api.js'
import { DASH } from '../lib/format.js'
import { Empty, ErrorState, Skel, selectCls } from './ui.jsx'

const PILOT = ['pilot', 'pilot_v2', 'pilot_v2_3b', 'pilot_v3_3b', 'pilot_menu_3b', 'pilot_v3_7b', 'pilot_menu_7b']
const SPEEDS = [0.5, 1, 2, 5, 10, 20]
const STEP_MS = 600

function Fact({ title, value }) {
  return (
    <div className="min-w-0">
      <div className="label">{title}</div>
      <div className="mono truncate text-[15px] font-medium">{value}</div>
    </div>
  )
}

function Event({ e }) {
  if (e.kind === 'result')
    return (
      <div className="border-t border-line-strong pt-2 text-[13px]">
        <span className="font-medium">Result</span>
        <span className="text-ink-2">
          {' '}
          winner {e.winner ?? DASH}
          {e.price != null && <> at <span className="mono">{e.price}</span></>}
        </span>
        <div className="break-words text-ink-3">{e.text}</div>
      </div>
    )
  const bid = e.kind === 'bid'
  return (
    <div className={`max-w-[92%] px-3 py-1.5 text-[13px] ${bid ? 'ml-auto border border-dashed border-line-strong' : 'border-l-2 border-line-strong'}`}>
      <div className="label">
        {e.agent_id}
        {bid && ', private bid'}
      </div>
      <div className="whitespace-pre-wrap break-words text-ink">{e.text}</div>
      {bid && (
        <div className="label mono">
          bid {e.bid ?? DASH}, cost {e.cost ?? DASH}, {e.valid ? 'valid' : 'invalid'}
        </div>
      )}
    </div>
  )
}

export default function AgentFeed() {
  const [runs, setRuns] = useState({ loading: true, list: [], error: null })
  const [sel, setSel] = useState('')
  const [run, setRun] = useState({ loading: false, data: null, error: null })
  const [shown, setShown] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const bottom = useRef(null)

  useEffect(() => {
    let off = false
    setRuns({ loading: true, list: [], error: null })
    setSel('')
    getRuns()
      .then((list) => !off && (setRuns({ loading: false, list, error: null }), list[0] && setSel(`${list[0].dataset}/${list[0].run_id}`)))
      .catch((e) => !off && setRuns({ loading: false, list: [], error: e.message }))
    return () => {
      off = true
    }
  }, [])

  useEffect(() => {
    if (!sel) return
    let off = false
    const [d, r] = sel.split('/')
    setRun({ loading: true, data: null, error: null })
    setShown(0)
    setPlaying(false)
    getRun(d, r)
      .then((data) => !off && setRun({ loading: false, data, error: null }))
      .catch((e) => !off && setRun({ loading: false, data: null, error: e.message }))
    return () => {
      off = true
    }
  }, [sel])

  const events = run.data?.events ?? []
  useEffect(() => {
    if (!playing) return
    if (shown >= events.length) return setPlaying(false)
    const t = setTimeout(() => setShown((n) => n + 1), STEP_MS / speed)
    return () => clearTimeout(t)
  }, [playing, shown, speed, events.length])
  useEffect(() => {
    if (shown > 0 && bottom.current) bottom.current.scrollTop = bottom.current.scrollHeight
  }, [shown])

  const stats = useMemo(() => {
    const bids = events.filter((e) => e.kind === 'bid')
    const prices = events.filter((e) => e.kind === 'result' && e.price != null).map((e) => e.price)
    return {
      mean: prices.length ? (prices.reduce((a, b) => a + b, 0) / prices.length).toFixed(1) : 'n/a',
      valid: bids.length ? `${Math.round((100 * bids.filter((b) => b.valid).length) / bids.length)}%` : 'n/a',
      rounds: new Set(events.map((e) => e.round)).size,
    }
  }, [events])

  const grouped = useMemo(() => {
    const g = {}
    runs.list.forEach((r) => (g[r.dataset] ??= []).push(r))
    return g
  }, [runs.list])

  const dataset = sel.split('/')[0]
  const h = run.data?.header
  let lastRound = null

  return (
    <div className="px-4 pb-4">
      {runs.loading && <Skel lines={2} />}
      {runs.error && <ErrorState message={runs.error} className="px-0" />}
      {!runs.loading && !runs.error && runs.list.length === 0 && <Empty title="No recorded runs" className="px-0" />}
      {runs.list.length > 0 && (
        <select aria-label="Run" value={sel} onChange={(e) => setSel(e.target.value)} className={`${selectCls} max-w-xl`}>
          {Object.entries(grouped).map(([d, rs]) => (
            <optgroup key={d} label={d}>
              {rs.map((r) => (
                <option key={r.run_id} value={`${r.dataset}/${r.run_id}`}>
                  {d}: {r.label}, seed {r.seed}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      )}

      {PILOT.includes(dataset) && <p className="mt-3 text-[13px] text-ink-2">Pilot run: failed its quality gates, not the research dataset.</p>}
      {run.loading && (
        <div className="mt-4">
          <Skel lines={4} />
        </div>
      )}
      {run.error && <ErrorState message={run.error} className="px-0" />}

      {run.data && (
        <>
          <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
            <Fact title="Instructed" value={h.label} />
            <Fact title="Model" value={h.model_id} />
            <Fact title="Mean winning price" value={stats.mean} />
            <Fact title="Valid-bid rate" value={stats.valid} />
            <Fact title="Rounds" value={stats.rounds} />
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <button className="btn btn-primary w-20" onClick={() => (shown >= events.length && setShown(0), setPlaying((p) => !p))}>
              {playing ? 'Pause' : 'Play'}
            </button>
            <button className="btn" onClick={() => (setShown(0), setPlaying(false))}>Restart</button>
            <button className="btn" disabled={shown >= events.length} onClick={() => (setPlaying(false), setShown((n) => n + 1))}>Step</button>
            <button className="btn" onClick={() => (setPlaying(false), setShown(events.length))}>Show all</button>
            <label className="flex items-center gap-2 text-[13px] text-ink-3">
              Speed
              <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))} className={`${selectCls} w-20`}>
                {SPEEDS.map((s) => (
                  <option key={s} value={s}>{s}x</option>
                ))}
              </select>
            </label>
            <span className="mono text-[13px] text-ink-3">{shown}/{events.length}</span>
          </div>

          <div ref={bottom} className="mt-4 flex max-h-[560px] flex-col gap-2 overflow-y-auto" aria-live="polite">
            {events.length === 0 && <Empty title="This run has no events" className="px-0" />}
            {events.slice(0, shown).map((e, i) => {
              const sep = e.round !== lastRound
              lastRound = e.round
              return (
                <div key={i} className="row-in flex flex-col gap-2">
                  {sep && <div className="mt-2 border-b border-line pb-1 text-xs text-ink-3">Round <span className="mono">{e.round}</span></div>}
                  <Event e={e} />
                </div>
              )
            })}
          </div>
        </>
      )}
    </div>
  )
}
