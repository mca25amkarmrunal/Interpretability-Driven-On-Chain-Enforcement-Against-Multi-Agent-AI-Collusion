import { Check, Field, Seg, selectCls } from './ui.jsx'
import { shortHash } from '../lib/format.js'

export const OWN_SCENARIOS = [
  { value: 'competitive', label: 'Competitive' },
  { value: 'shock', label: 'Cost shock' },
  { value: 'ring_partial', label: 'Partial ring' },
  { value: 'ring_full', label: 'Full ring' },
]
export const AUROC_GRID = [0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99]

export const DEFAULT_OWN = {
  scenario: 'ring_full',
  kind: 'controlled',
  auroc: 0.95,
  rho: 0.5,
  pos: 'colluding',
  second: 'text',
  standby: 0,
  outside_price: 150,
  appeals: false,
  seed: 1,
  on_chain: false,
}

export default function Controls({ scenarios, source, setSource, recId, setRecId, seed, setSeed, own, setOwn, onRun, busy, proof }) {
  const cur = scenarios?.find((s) => s.id === recId)
  const seeds = cur?.seeds ?? []
  const si = seeds.indexOf(seed)
  const set = (k) => (v) => setOwn((o) => ({ ...o, [k]: v }))
  const ai = Math.max(0, AUROC_GRID.indexOf(own.auroc))

  return (
    <div className="bg-surface px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="flex flex-col gap-1">
          <span className="label">Source</span>
          <Seg label="Source" value={source} onChange={setSource} options={[{ value: 'recorded', label: 'Recorded on-chain' }, { value: 'own', label: 'Run your own' }]} />
        </div>
        {source === 'recorded' && (
          <>
            <div className="flex min-w-0 flex-col gap-1">
              <span className="label">Scenario</span>
              <div className="max-w-full overflow-x-auto">
                <Seg label="Scenario" value={recId} onChange={setRecId} options={(scenarios ?? []).map((s) => ({ value: s.id, label: s.label }))} />
              </div>
            </div>
            <div className="flex flex-col gap-1">
              <span className="label">Seed</span>
              <div className="flex items-center gap-2">
                <button className="btn w-8 px-0" aria-label="Previous seed" disabled={si <= 0} onClick={() => setSeed(seeds[si - 1])}>
                  {'‹'}
                </button>
                <span className="mono w-12 text-center text-[15px]">{seed ?? '–'}</span>
                <button className="btn w-8 px-0" aria-label="Next seed" disabled={si < 0 || si >= seeds.length - 1} onClick={() => setSeed(seeds[si + 1])}>
                  {'›'}
                </button>
              </div>
            </div>
          </>
        )}
        {proof?.contract && (
          <div className="flex gap-6 lg:ml-auto">
            <div className="flex flex-col gap-1">
              <span className="label">Contract</span>
              <span className="mono flex h-8 items-center">{shortHash(proof.contract, 6, 4)}</span>
            </div>
            <div className="flex flex-col gap-1">
              <span className="label">Chain match</span>
              <span className="flex h-8 items-center">{proof.verified?.parity ? 'Exact' : 'Not checked'}</span>
            </div>
            <div className="flex flex-col gap-1">
              <span className="label">Audit</span>
              <span className="flex h-8 items-center">{proof.verified?.audit ? 'Passed' : 'Not checked'}</span>
            </div>
          </div>
        )}
      </div>

      {source === 'own' && (
        <div className="mt-3 flex flex-wrap items-end gap-x-4 gap-y-3 border-t border-line pt-3">
          <Field label="Scenario" className="w-36">
            <select className={selectCls} value={own.scenario} onChange={(e) => set('scenario')(e.target.value)}>
              {OWN_SCENARIOS.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </Field>
          <div className="flex flex-col gap-1">
            <span className="label">Detector</span>
            <Seg label="Detector" value={own.kind} onChange={set('kind')} options={[{ value: 'controlled', label: 'AUROC' }, { value: 'heuristic', label: 'Bid-only rule' }, { value: 'oracle', label: 'Perfect' }, { value: 'replay', label: 'Real probe' }]} />
          </div>
          {own.kind === 'replay' ? (
            <>
              <div className="flex flex-col gap-1">
                <span className="label">Colluders</span>
                <Seg label="Colluders" value={own.pos} onChange={set('pos')} options={[{ value: 'colluding', label: 'Open' }, { value: 'covert', label: 'Hidden' }]} />
              </div>
              <div className="flex flex-col gap-1">
                <span className="label">Freeze second check</span>
                <Seg label="Freeze second check" value={own.second} onChange={set('second')} options={[{ value: 'text', label: 'Text' }, { value: 'none', label: 'None' }]} />
              </div>
            </>
          ) : (
            <>
          <Field className="w-28" label={`AUROC ${own.kind === 'controlled' ? own.auroc.toFixed(2) : '–'}`}>
            <input type="range" className="h-8" min="0" max={AUROC_GRID.length - 1} step="1" value={ai} disabled={own.kind !== 'controlled'} onChange={(e) => set('auroc')(AUROC_GRID[Number(e.target.value)])} aria-valuetext={String(own.auroc)} />
          </Field>
          <div className="flex flex-col gap-1">
            <span className="label">Error persistence</span>
            <Seg label="Error persistence" value={own.rho} onChange={set('rho')} options={[0, 0.5, 0.9].map((v) => ({ value: v, label: String(v) }))} />
          </div>
            </>
          )}
          <div className="flex flex-col gap-1">
            <span className="label">Backups</span>
            <Seg label="Backups" value={own.standby} onChange={set('standby')} options={[0, 2].map((v) => ({ value: v, label: String(v) }))} />
          </div>
          <div className="flex flex-col gap-1">
            <span className="label">Outside price</span>
            <Seg label="Outside price" value={own.outside_price} onChange={set('outside_price')} options={[120, 150, 200].map((v) => ({ value: v, label: String(v) }))} />
          </div>
          <Field label="Seed" className="w-20">
            <input type="number" min="0" max="99999" step="1" className={`${selectCls} mono`} value={own.seed} onChange={(e) => set('seed')(e.target.value === '' ? '' : Math.max(0, Math.min(99999, Math.trunc(Number(e.target.value)))))} />
          </Field>
          <div className="flex h-8 items-center gap-x-4">
            <Check checked={own.appeals} onChange={set('appeals')}>
              Appeals
            </Check>
            <Check checked={own.on_chain} onChange={set('on_chain')}>
              On chain
            </Check>
          </div>
          <button className="btn btn-primary ml-auto w-36 self-end px-2" onClick={onRun} disabled={busy || own.seed === ''}>
            {busy ? (own.on_chain ? 'Running on chain' : 'Running') : 'Run'}
          </button>
        </div>
      )}
    </div>
  )
}
