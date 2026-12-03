import { useEffect, useMemo, useState } from 'react'
import { STATIC, connectSocket } from './services/api.js'
import Market from './pages/Market.jsx'
import Results from './pages/Results.jsx'
import Details from './pages/Details.jsx'

const TABS = [
  { id: 'results', label: 'Results', Page: Results },
  { id: 'market', label: 'Live demo', Page: Market },
  { id: 'details', label: 'Evidence', Page: Details },
]

function parseHash() {
  const [path, query = ''] = location.hash.replace(/^#\/?/, '').split('?')
  const id = TABS.some((t) => t.id === path) ? path : 'results'
  const q = new URLSearchParams(query)
  return { id, scenario: q.get('scenario'), seed: q.get('seed') != null ? Number(q.get('seed')) : null }
}

export default function App() {
  const [route, setRoute] = useState(parseHash)
  const [connected, setConnected] = useState(false)

  useEffect(() => {
    const on = () => setRoute(parseHash())
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  useEffect(() => connectSocket({ onStatus: setConnected, onMessage: () => {} }), [])

  const tab = TABS.find((t) => t.id === route.id)
  const jump = useMemo(() => (route.id === 'market' && route.scenario && Number.isFinite(route.seed) ? { scenario: route.scenario, seed: route.seed } : null), [route])
  useEffect(() => {
    document.title = `${tab.label} | Collusion Enforcement`
  }, [tab])

  return (
    <div className="min-h-dvh">
      <header className="bg-header text-white">
        <div className="mx-auto flex min-h-14 max-w-[1920px] flex-wrap items-center justify-between gap-x-8 px-4 lg:flex-nowrap">
          <div className="flex h-12 items-center text-[15px] font-semibold tracking-tight lg:h-14">Collusion Enforcement</div>
          <nav aria-label="Sections" className="order-3 -mx-4 flex h-11 w-[calc(100%+32px)] items-stretch overflow-x-auto border-t border-white/15 px-2 lg:order-none lg:mx-0 lg:h-14 lg:w-auto lg:flex-1 lg:border-0 lg:px-0">
            {TABS.map((t) => (
              <a
                key={t.id}
                href={`#/${t.id}`}
                aria-current={t.id === route.id ? 'page' : undefined}
                className={'flex items-center border-b-2 px-3 text-[13px] hover:text-white focus-visible:outline-white lg:px-4 ' + (t.id === route.id ? 'border-white font-medium text-white' : 'border-transparent text-white/70')}
              >
                {t.label}
              </a>
            ))}
          </nav>
          <div className="flex h-12 items-center gap-4 text-xs text-white/70 lg:h-14" role="status">
            <span className="flex items-center gap-2">
              <span className={'inline-block size-2.5 rounded-full border border-white ' + (STATIC || connected ? 'bg-white' : 'bg-transparent')} aria-hidden="true" />
              {STATIC ? 'Saved results' : connected ? 'Connected' : 'Not connected'}
            </span>
          </div>
        </div>
      </header>
      <main>{tab.id === 'market' ? <Market jump={jump} /> : <tab.Page />}</main>
    </div>
  )
}
