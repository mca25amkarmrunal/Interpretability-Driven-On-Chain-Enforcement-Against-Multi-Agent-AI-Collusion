import { getChain, getFindings, getHealth, getPilots } from '../services/api.js'
import { useAsync } from '../lib/geom.js'
import { DASH, num, shortHash } from '../lib/format.js'
import { ErrorState, Grid, Page, Panel, Skel } from '../components/ui.jsx'

const LABELS = {
  config: 'Config loaded',
  autogen: 'AutoGen importable',
  torch_mps: 'PyTorch with MPS',
  chain: 'Local chain (127.0.0.1:8545)',
  ollama: 'Ollama binary',
}

function Mark({ ok }) {
  return ok ? (
    <svg width="14" height="14" viewBox="0 0 14 14" role="img" aria-label="ok">
      <path d="M2 7.5L5.5 11L12 3.5" fill="none" stroke="var(--color-ink)" strokeWidth="2" />
    </svg>
  ) : (
    <svg width="12" height="12" viewBox="0 0 12 12" role="img" aria-label="not ok">
      <rect width="12" height="12" fill="var(--color-ink)" />
    </svg>
  )
}

export default function System() {
  const h = useAsync(getHealth, [])
  const f = useAsync(getFindings, [])
  const c = useAsync(getChain, [])
  const p = useAsync(getPilots, [])

  const files = [
    f.data && { label: 'Findings', path: f.data.meta?.name ? `data/bridge_first/${f.data.meta.name}/results.json` : null, note: f.data.meta ? `${num(f.data.meta.runs)} runs, ${num(f.data.meta.cells)} cells` : null },
    c.data && { label: 'On-chain runs', path: c.data.meta?.source ? `${c.data.meta.source}` : null, note: c.data.meta?.created_utc },
    ...(p.data ? [...new Set(p.data.rows.map((r) => r.source).filter(Boolean))].map((s) => ({ label: 'Pilots', path: s })) : []),
    p.data && { label: 'Pass marks', path: 'docs/PHASE1_PILOT_SPEC.md' },
  ].filter(Boolean)

  return (
    <Page>
      <div className="grid grid-cols-1 gap-2 lg:grid-cols-2">
        <Grid className="flex flex-col">
          <Panel className="flex-1" title="Health" right={h.data && <span className="mono">{h.data.status}, v{h.data.version}</span>}>
            {h.status === 'error' ? (
              <ErrorState message={h.error} onRetry={h.reload} />
            ) : h.status === 'loading' ? (
              <div className="p-4">
                <Skel lines={5} />
              </div>
            ) : (
              <ul className="m-0 list-none p-0">
                {Object.entries(h.data.checks).map(([k, v]) => (
                  <li key={k} className="grid grid-cols-[20px_1fr] gap-x-3 border-t border-line px-4 py-3">
                    <span className="pt-0.5">
                      <Mark ok={v.ok} />
                    </span>
                    <div className="min-w-0">
                      <div className="text-[13px] font-medium">
                        {LABELS[k] ?? k} <span className="font-normal text-ink-3">{v.ok ? 'ok' : 'not ok'}</span>
                      </div>
                      <div className="break-words text-xs text-ink-3">{v.detail}</div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </Grid>

        <Grid className="flex flex-col">
          <Panel className="flex-1" title="Data files">
            {[f, c, p].some((x) => x.status === 'error') && (
              <ErrorState
                message={[f, c, p].find((x) => x.status === 'error').error}
                onRetry={() => [f, c, p].filter((x) => x.status === 'error').forEach((x) => x.reload())}
              />
            )}
            {[f, c, p].every((x) => x.status === 'loading') ? (
              <div className="p-4">
                <Skel lines={4} />
              </div>
            ) : (
              <ul className="m-0 list-none p-0">
                {files.map((x, i) => (
                  <li key={i} className="grid grid-cols-[96px_1fr] gap-x-3 border-t border-line px-4 py-3 text-[13px]">
                    <span className="text-ink-3">{x.label}</span>
                    <div className="min-w-0">
                      <div className="mono break-all">{x.path ?? DASH}</div>
                      {x.note && <div className="text-xs text-ink-3">{x.note}</div>}
                    </div>
                  </li>
                ))}
                {f.data?.meta?.config_hash && (
                  <li className="grid grid-cols-[96px_1fr] gap-x-3 border-t border-line px-4 py-3 text-[13px]">
                    <span className="text-ink-3">Hashes</span>
                    <div className="mono min-w-0 text-xs text-ink-2">
                      <div>config {shortHash(f.data.meta.config_hash, 10, 6)}</div>
                      <div>code {shortHash(f.data.meta.code_hash, 10, 6)}</div>
                    </div>
                  </li>
                )}
              </ul>
            )}
          </Panel>
        </Grid>
      </div>
    </Page>
  )
}
