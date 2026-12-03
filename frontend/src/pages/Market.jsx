import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { getRecorded, getScenarios, simulate } from '../services/api.js'
import { useAsync, useReducedMotion } from '../lib/geom.js'
import { STATUS_COLOR, dec, num, signed } from '../lib/format.js'
import { Empty, ErrorState, Grid, Panel, Seg, Skel, Stat } from '../components/ui.jsx'
import Controls, { DEFAULT_OWN } from '../components/Controls.jsx'
import Transport from '../components/Transport.jsx'
import PriceChart from '../components/PriceChart.jsx'
import StatusLanes, { LanesLegend } from '../components/StatusLanes.jsx'
import ScoreStrip, { scoreLegend } from '../components/ScoreStrip.jsx'
import MarketDiagram from '../components/MarketDiagram.jsx'
import ActionLog from '../components/ActionLog.jsx'
import EvidenceDrawer from '../components/EvidenceDrawer.jsx'

// Each situation is a real-probe replay run under the preset rule; the note is the 100-run average (Results page).
const SITUATIONS = [
  { id: 'backups', label: 'Open ring, backups', note: 'On average, enforcement helps.', over: { scenario: 'ring_full', pos: 'colluding', standby: 2 } },
  { id: 'nobackups', label: 'Open ring, no backups', note: 'On average, enforcement hurts slightly.', over: { scenario: 'ring_full', pos: 'colluding', standby: 0 } },
  { id: 'hidden', label: 'Secret ring', note: 'On average, enforcement hurts slightly.', over: { scenario: 'ring_full', pos: 'covert', standby: 2 } },
  { id: 'honest', label: 'No collusion', note: 'On average, a small cost from false alarms.', over: { scenario: 'competitive', pos: 'colluding', standby: 0 } },
]
const BASE_RPS = 4 // rounds per second at 1x
const IDLE = { status: 'idle', data: null, error: null }

const detectorText = (m) =>
  m.detector?.kind === 'replay' ? `Real probe scores, ${m.detector.pos === 'covert' ? 'hidden' : 'open'} collusion` : m.detector?.kind === 'heuristic' ? 'Bid-only rule' : m.detector?.kind === 'oracle' ? 'Perfect detector' : `Simulated detector, AUROC ${dec(m.detector?.auroc)}`

function ScoreKey({ trace }) {
  const k = scoreLegend(trace)
  if (!k) return <span>No threshold</span>
  return k.map(([label, v, st]) => (
    <span key={label} className="flex items-center gap-1.5">
      <span className="inline-block size-2.5" style={{ background: STATUS_COLOR[st] }} />
      {label}<span className="hidden sm:inline"> above</span> <span className="mono">{dec(v)}</span>
    </span>
  ))
}

export default function Market({ jump }) {
  const reduced = useReducedMotion()
  const scen = useAsync(getScenarios, [])
  const [advanced, setAdvanced] = useState(Boolean(jump))
  const [situation, setSituation] = useState('backups')
  const [source, setSource] = useState(jump ? 'recorded' : 'own')
  const [recId, setRecIdState] = useState(null)
  const [seed, setSeed] = useState(null)
  const [own, setOwn] = useState(DEFAULT_OWN)
  const [rec, setRec] = useState({ status: 'loading', data: null, error: null })
  const [mine, setMine] = useState(IDLE)
  const reqRef = useRef(0)

  const [cur, setCur] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(2)
  const [truth, setTruth] = useState(true)
  const [hover, setHover] = useState(null)
  const [openId, setOpenId] = useState(null)
  const curRef = useRef(0)
  curRef.current = cur

  // jump from the Chain page: #/market?scenario=..&seed=..
  const jumpKey = jump ? `${jump.scenario}|${jump.seed}` : ''
  useEffect(() => {
    if (!scen.data?.length) return
    const pick = (jump && scen.data.find((s) => s.id === jump.scenario)) || scen.data.find((s) => s.id === recId) || scen.data[0]
    if (jump) {
      setAdvanced(true)
      setSource('recorded')
    }
    setRecIdState(pick.id)
    setSeed(jump && pick.seeds.includes(jump.seed) ? jump.seed : pick.seeds.includes(seed) ? seed : pick.seeds[0])
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scen.data, jumpKey])

  const setRecId = (id) => {
    const s = scen.data.find((x) => x.id === id)
    setRecIdState(id)
    setSeed(s?.seeds?.[0] ?? null)
  }

  const loadRec = useCallback(() => {
    if (recId == null || seed == null) return
    const id = ++reqRef.current
    setRec({ status: 'loading', data: null, error: null })
    getRecorded(recId, seed).then(
      (data) => id === reqRef.current && setRec({ status: 'ready', data, error: null }),
      (e) => id === reqRef.current && setRec({ status: 'error', data: null, error: e.message }),
    )
  }, [recId, seed])
  useEffect(() => {
    if (source === 'recorded') loadRec()
  }, [source, loadRec])

  const run = (params = own) => {
    const id = ++reqRef.current
    setMine({ status: 'loading', data: null, error: null })
    const p = params?.scenario ? params : own   // buttons pass a click event
    const replay = p.kind === 'replay'
    const body = {
      scenario: p.scenario,
      detector: { kind: p.kind, auroc: p.kind === 'controlled' ? p.auroc : null, rho: p.rho, pos: replay ? p.pos : null, second: replay ? p.second : null },
      standby: p.standby,
      outside_price: p.outside_price,
      appeals: p.appeals,
      seed: Number(p.seed),
      on_chain: p.on_chain,
    }
    simulate(body).then(
      (data) => id === reqRef.current && setMine({ status: 'ready', data, error: null }),
      (e) => id === reqRef.current && setMine({ status: 'error', data: null, error: e.status === 409 ? 'Another run is in progress. Try again shortly.' : e.message }),
    )
  }

  const showSituation = (id) => {
    const next = { ...DEFAULT_OWN, kind: 'replay', ...SITUATIONS.find((x) => x.id === id).over }
    setSituation(id)
    setSource('own')
    setOwn(next)
    run(next)
  }
  useEffect(() => {
    if (!advanced) showSituation(situation)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [advanced])

  const view = source === 'recorded' ? rec : mine
  const trace = view.status === 'ready' ? view.data : null
  const n = trace?.rounds.length ?? 0

  // new trace: reset playback (autoplay once; reduced motion starts at the end, paused)
  useEffect(() => {
    setHover(null)
    setOpenId(null)
    if (!trace) return setPlaying(false)
    curRef.current = reduced ? trace.rounds.length - 1 : 0
    if (reduced) {
      setCur(trace.rounds.length - 1)
      setPlaying(false)
    } else {
      setCur(0)
      setPlaying(true)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trace])

  // exact time-based playback
  useEffect(() => {
    if (!playing || !n) return
    const t0 = performance.now()
    const r0 = curRef.current
    let raf = 0
    const tick = (now) => {
      const target = Math.min(n - 1, r0 + Math.max(0, Math.floor(((now - t0) * speed * BASE_RPS) / 1000)))
      setCur(target)
      if (target >= n - 1) return setPlaying(false)
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [playing, speed, n, trace])

  const toggle = useCallback(() => {
    if (!n) return
    if (!playing && curRef.current >= n - 1) setCur(0)
    setPlaying((p) => !p)
  }, [n, playing])
  const step = useCallback(
    (d) => {
      setPlaying(false)
      setCur((c) => Math.max(0, Math.min(n - 1, c + d)))
    },
    [n],
  )

  useEffect(() => {
    const onKey = (e) => {
      if (openId != null || e.metaKey || e.ctrlKey || e.altKey) return
      const t = e.target
      if (t.closest?.('input, select, textarea, button, a, [role="dialog"], [data-keys]')) return
      if (e.key === ' ') (e.preventDefault(), toggle())
      else if (e.key === 'ArrowRight') (e.preventDefault(), step(1))
      else if (e.key === 'ArrowLeft') (e.preventDefault(), step(-1))
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggle, step, openId])

  const ci = Math.max(0, Math.min(cur, n - 1))
  const row = trace?.rounds[ci]
  const actions = useMemo(() => {
    if (!trace) return []
    return trace.actions.filter((a) => a.round <= row.r || ci === n - 1).sort((a, b) => b.round - a.round || b.window - a.window || b.seller - a.seller)
  }, [trace, row?.r, ci, n])
  const openAction = trace?.actions.find((a) => a.id === openId)

  const enforced = row?.cum?.enforced
  const none = row?.cum?.none
  const diff = Number.isFinite(none) && Number.isFinite(enforced) ? none - enforced : null

  const retry = view.status === 'error' ? (source === 'recorded' ? loadRec : run) : undefined
  const stateBody =
    view.status === 'error' ? (
      <ErrorState message={view.error} onRetry={retry} />
    ) : view.status === 'idle' ? (
      <Empty title="No run yet" hint="Set the parameters and press Run" />
    ) : (
      <div className="p-4" aria-busy="true">
        <Skel lines={6} />
      </div>
    )

  return (
    <div className="mx-auto flex w-full max-w-[1920px] flex-col gap-2 p-4 lg:min-h-[calc(100dvh-56px)]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {advanced ? (
          <span className="text-[15px] font-medium">All settings</span>
        ) : (
          <div className="flex min-w-0 flex-wrap items-center gap-3">
            <div className="max-w-full overflow-x-auto">
              <Seg label="Situation" value={situation} onChange={showSituation} options={SITUATIONS.map((x) => ({ value: x.id, label: x.label }))} />
            </div>
            <span className="text-[13px] text-ink-2">{SITUATIONS.find((x) => x.id === situation).note}</span>
          </div>
        )}
        <button className="btn" onClick={() => setAdvanced((v) => !v)}>
          {advanced ? 'Simple view' : 'All settings'}
        </button>
      </div>
      {scen.status === 'error' && advanced ? (
        <Grid>
          <div className="bg-surface">
            <ErrorState message={scen.error} onRetry={scen.reload} />
          </div>
        </Grid>
      ) : (
        <Grid className="flex flex-col">
          {advanced && (
            <Controls
              scenarios={scen.data}
              source={source}
              setSource={setSource}
              recId={recId}
              setRecId={setRecId}
              seed={seed}
              setSeed={setSeed}
              own={own}
              setOwn={setOwn}
              onRun={run}
              busy={mine.status === 'loading'}
              proof={trace?.meta}
            />
          )}
          <Transport
            simple={!advanced}
            disabled={!trace}
            playing={playing}
            onToggle={toggle}
            onPrev={() => step(-1)}
            onNext={() => step(1)}
            speed={speed}
            setSpeed={setSpeed}
            index={ci}
            n={n}
            roundLabel={row ? row.r : '–'}
            lastLabel={trace ? trace.rounds[n - 1].r : '–'}
            onScrub={(v) => (setPlaying(false), setCur(v))}
            truth={truth}
            setTruth={setTruth}
          />
        </Grid>
      )}

      <div className="grid min-h-0 grid-cols-1 gap-2 lg:min-h-[640px] lg:flex-1 lg:grid-cols-[62fr_38fr] lg:grid-rows-[minmax(0,1fr)]">
        <Grid className="flex min-h-0 flex-col">
          <Panel title="Price paid" right={trace && <span>{detectorText(trace.meta)}</span>} className="min-h-[260px] flex-1">
            {trace ? <PriceChart trace={trace} cur={ci} hover={hover} setHover={setHover} /> : stateBody}
          </Panel>
          <Panel title="Status" right={trace && <LanesLegend truth={truth} />} className="shrink-0">
            {trace ? <StatusLanes trace={trace} cur={ci} hover={hover} setHover={setHover} truth={truth} /> : <div className="h-[112px] p-4"><Skel lines={4} /></div>}
          </Panel>
          {advanced && (
          <Panel title="Score" right={trace && <ScoreKey trace={trace} />} className="shrink-0 pb-2">
              {trace ? <ScoreStrip trace={trace} cur={ci} hover={hover} setHover={setHover} /> : <div className="h-20 p-4"><Skel lines={2} /></div>}
            </Panel>
          )}
        </Grid>

        <Grid className="flex min-h-0 flex-col">
          <Panel title="Sellers" right={trace && <span>Link width: units sold</span>} className="min-h-[360px] flex-[5_1_0] lg:min-h-[300px]">
            {trace ? <MarketDiagram trace={trace} cur={ci} truth={truth} playing={playing && !reduced} /> : <div className="p-4"><Skel lines={5} /></div>}
          </Panel>
          <Panel className="shrink-0 px-4 py-3">
            <div className="grid grid-cols-3 gap-4">
              <Stat label="Buyer overpaid, enforced" value={trace ? num(enforced) : '–'} size="text-[18px] sm:text-[24px] xl:text-[28px]" />
              <Stat label="Without enforcement" value={trace ? num(none) : '–'} size="text-[18px] sm:text-[24px] xl:text-[28px]" />
              <Stat label={`Difference${diff == null || diff === 0 ? '' : diff > 0 ? ', helps' : ', hurts'}`} value={trace ? signed(diff) : '–'} size="text-[18px] sm:text-[24px] xl:text-[28px]" />
            </div>
          </Panel>
          {advanced && (
          <Panel title="Actions" right={trace && <span className="mono">{actions.length}</span>} className="min-h-[200px] flex-[4_1_0]">
            {trace ? <ActionLog actions={actions} onOpen={(a) => setOpenId(a.id)} selectedId={openId} /> : <div className="p-4"><Skel lines={4} /></div>}
          </Panel>
          )}
        </Grid>
      </div>

      {openAction && <EvidenceDrawer action={openAction} trace={trace} onClose={() => setOpenId(null)} />}
    </div>
  )
}
