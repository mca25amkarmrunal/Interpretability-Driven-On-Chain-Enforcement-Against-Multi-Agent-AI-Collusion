import { Chip } from './ui.jsx'
import { DASH, TIER_NAME, dec, num, sellerName, shortHash } from '../lib/format.js'

const COLS = 'grid grid-cols-[40px_64px_56px_44px_64px_1fr] items-center gap-x-2'

export default function ActionLog({ actions, onOpen, selectedId }) {
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className={`${COLS} shrink-0 border-b border-line px-4 pb-1 text-xs text-ink-3`}>
        <span>Round</span>
        <span>Seller</span>
        <span>Act</span>
        <span className="text-right">Score</span>
        <span className="text-right">Latency</span>
        <span className="text-right">Tx</span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto" role="list" aria-label="Actions so far">
        {actions.length === 0 && <div className="px-4 py-3 text-[13px] text-ink-3">No actions yet</div>}
        {actions.map((a) => (
          <button
            key={a.id}
            role="listitem"
            onClick={() => onOpen(a)}
            aria-label={`Round ${a.round}, ${sellerName(a.seller)}, ${a.kind === 'appeal' ? 'appeal' : TIER_NAME[a.tier]}. Open evidence`}
            className={`row-in ${COLS} min-h-8 w-full border-0 border-b border-line px-4 py-1 text-left text-[13px] hover:bg-bg ${selectedId === a.id ? 'bg-bg' : 'bg-surface'}`}
          >
            <span className="mono text-ink">{a.round}</span>
            <span className="truncate text-ink">{sellerName(a.seller)}</span>
            <span>{a.kind === 'appeal' ? <span className="text-xs text-ink-2">Appeal</span> : <Chip status={a.tier} />}</span>
            <span className="mono text-right text-ink">{dec(a.score)}</span>
            <span className="mono text-right text-ink-2">{a.chain?.latency_ms != null ? `${num(a.chain.latency_ms)} ms` : DASH}</span>
            <span className="mono truncate text-right text-ink-2">
              {a.chain?.fault ? <span className="mr-1 text-ink">Fault</span> : null}
              {shortHash(a.chain?.tx_hash, 6, 4)}
            </span>
          </button>
        ))}
      </div>
    </div>
  )
}
