import { useCallback, useEffect, useRef, useState } from 'react'
import { STATIC, verify } from '../services/api.js'
import { Chip } from './ui.jsx'
import { DASH, TIER_NAME, dec, num, sellerName, shortHash, text } from '../lib/format.js'

function KV({ k, v, mono = true, children }) {
  return (
    <div className="grid grid-cols-[112px_1fr] gap-x-3 border-b border-line py-1.5 text-[13px] last:border-b-0">
      <dt className="text-ink-3">{k}</dt>
      <dd className={`min-w-0 break-all text-ink ${mono ? 'mono' : ''}`}>
        {children ?? v}
      </dd>
    </div>
  )
}

const norm = (h) => String(h ?? '').toLowerCase().replace(/^0x/, '')
const flat = (v) => (v !== null && typeof v === 'object' ? JSON.stringify(v) : text(v))

function Mark({ ok }) {
  return ok ? (
    <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true" className="inline">
      <path d="M2 7.5L5.5 11L12 3.5" fill="none" stroke="var(--color-ink)" strokeWidth="2" />
    </svg>
  ) : (
    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" className="inline">
      <rect width="12" height="12" fill="var(--color-ink)" />
    </svg>
  )
}

export default function EvidenceDrawer({ action, trace, onClose }) {
  const ref = useRef(null)
  const opener = useRef(document.activeElement)
  const [check, setCheck] = useState(null) // {label, hash, match} | {error}
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const m = trace.meta
  const c = action.chain
  const ev = action.evidence

  useEffect(() => {
    setCheck(null)
  }, [action.id])

  useEffect(() => {
    const el = ref.current
    el?.querySelector('[data-autofocus]')?.focus()
    const back = opener.current
    return () => back?.focus?.()
  }, [])

  const onKey = useCallback(
    (e) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        onClose()
      }
      if (e.key !== 'Tab') return
      const f = [...ref.current.querySelectorAll('button:not(:disabled), [href], input, select, [tabindex]:not([tabindex="-1"])')]
      if (!f.length) return
      const first = f[0]
      const last = f[f.length - 1]
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault()
        last.focus()
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault()
        first.focus()
      }
    },
    [onClose],
  )

  const run = async (tamper) => {
    setBusy(true)
    try {
      let record = ev
      if (tamper) {
        record = JSON.parse(JSON.stringify(ev))
        const key = Object.keys(record).find((k) => /score/i.test(k) && typeof record[k] === 'number') ?? Object.keys(record).find((k) => typeof record[k] === 'number')
        if (!key) throw new Error('No numeric field to change')
        record[key] = Math.round((record[key] + 0.01) * 1e9) / 1e9
      }
      const { hash } = await verify(record)
      setCheck({ label: tamper ? 'Score changed by 0.01' : 'Recomputed', hash, match: norm(hash) === norm(c?.evidence_hash) })
    } catch (e) {
      setCheck({ error: e.message })
    } finally {
      setBusy(false)
    }
  }

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(c.signature)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      /* clipboard unavailable */
    }
  }

  const title = action.kind === 'appeal' ? 'Appeal' : TIER_NAME[action.tier]
  return (
    <div className="fixed inset-0 z-50" onKeyDown={onKey}>
      <div className="absolute inset-0 bg-ink/30" onClick={onClose} aria-hidden="true" />
      <aside
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label={`Evidence, ${title}, ${sellerName(action.seller)}, round ${action.round}`}
        className="sheet-in absolute right-0 top-0 flex h-full w-[440px] max-w-full flex-col border-l border-line-strong bg-surface"
      >
        <div className="flex h-14 shrink-0 items-center justify-between border-b border-line px-4">
          <div className="flex items-center gap-3">
            {action.kind !== 'appeal' && <Chip status={action.tier} />}
            <div>
              <div className="text-[15px] font-medium leading-tight">
                {title}, {sellerName(action.seller)}
              </div>
              <div className="label">
                Round <span className="mono">{action.round}</span>, window <span className="mono">{action.window}</span>
              </div>
            </div>
          </div>
          <button className="btn" onClick={onClose} data-autofocus>
            Close
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
          {c?.fault && (
            <div className="mt-4 border border-ink px-3 py-2 text-[13px]">
              Injected fault: <span className="font-medium">{String(c.fault).replace('_', ' ')}</span>, recovered
            </div>
          )}

          <h3 className="mb-1 mt-4 text-[13px] font-medium">Decision</h3>
          <dl>
            <KV k="Score" v={dec(action.score, 3)} />
            <KV k="Second score" v={dec(action.score2, 3)} />
            <KV k="Thresholds" v={m.thresholds ? `t1 ${dec(m.thresholds.t1)}  t2 ${dec(m.thresholds.t2)}  t3 ${dec(m.thresholds.t3)}  t3b ${dec(m.thresholds.t3_second)}` : DASH} />
            <KV k="Tier" v={action.tier ? `${action.tier}, ${TIER_NAME[action.tier]}` : DASH} mono={false} />
            {action.wrongful != null && <KV k="Wrongful" v={action.wrongful ? 'Yes' : 'No'} mono={false} />}
            {action.kind === 'appeal' && <KV k="Appeal" v={action.upheld == null ? DASH : action.upheld ? 'Upheld' : 'Denied'} mono={false} />}
          </dl>

          <h3 className="mb-1 mt-5 text-[13px] font-medium">Chain</h3>
          {c ? (
            <dl>
              <KV k="Contract" v={m.contract ? shortHash(m.contract, 8, 6) : DASH} />
              <KV k="Block" v={num(c.block)} />
              <KV k="Nonce" v={num(c.nonce)} />
              <KV k="Tx" v={shortHash(c.tx_hash, 10, 8)} />
              <KV k="Gas" v={num(c.gas)} />
              <KV k="Latency" v={c.latency_ms != null ? `${num(c.latency_ms)} ms` : DASH} />
              <KV k="Attempts" v={num(c.attempts)} />
              <KV k="Signer" v={m.signer ? shortHash(m.signer, 8, 6) : DASH} />
              <KV k="State" v={text(c.state)} mono={false} />
              <KV k="Signature">
                {shortHash(c.signature, 10, 8)}{' '}
                {c.signature && (
                  <button className="ml-2 text-[13px] text-enforced underline" onClick={copy}>
                    {copied ? 'Copied' : 'Copy'}
                  </button>
                )}
              </KV>
            </dl>
          ) : (
            <p className="py-2 text-[13px] text-ink-3">{m.source === 'recorded' ? 'Transaction not stored' : 'Off-chain run'}</p>
          )}

          <h3 className="mb-1 mt-5 text-[13px] font-medium">Evidence record</h3>
          {ev ? (
            <>
              <dl>
                {Object.entries(ev).map(([k, v]) => (
                  <KV key={k} k={k} v={flat(v)} />
                ))}
              </dl>
            </>
          ) : (
            <p className="py-2 text-[13px] text-ink-3">No evidence record</p>
          )}
        </div>

        {ev && !STATIC && (
          <div className="shrink-0 border-t border-line-strong px-4 py-3" aria-live="polite">
            <div className="flex items-center gap-2">
              <button className="btn btn-primary" onClick={() => run(false)} disabled={busy}>
                Recompute hash
              </button>
              <button className="btn" onClick={() => run(true)} disabled={busy}>
                Tamper
              </button>
              {check && !check.error && (
                <span className="ml-auto flex items-center gap-2 text-[15px] font-medium">
                  <Mark ok={check.match} />
                  {check.match ? 'Match' : 'Mismatch'}
                </span>
              )}
            </div>
            {check?.error && <div className="mt-2 text-[13px]">Verify failed: {check.error}</div>}
            {check && !check.error && (
              <dl className="mb-0 mt-2">
                <KV k={check.label === 'Recomputed' ? 'Computed' : 'Tampered'} v={shortHash(check.hash, 10, 8)} />
                <KV k={c ? 'On chain' : 'Original'} v={shortHash(c?.evidence_hash, 10, 8)} />
              </dl>
            )}
          </div>
        )}
      </aside>
    </div>
  )
}
