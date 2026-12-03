import { useState } from 'react'
import { Page, Seg } from '../components/ui.jsx'
import Findings from './Findings.jsx'
import Chain from './Chain.jsx'
import Detection from './Detection.jsx'
import System from './System.jsx'

const VIEWS = { findings: ['Simulated study', Findings], chain: ['Chain checks', Chain], detection: ['Early attempts', Detection], system: ['System', System] }

export default function Details() {
  const [view, setView] = useState('findings')
  const View = VIEWS[view][1]
  return (
    <>
      <div className="mx-auto w-full max-w-[1920px] overflow-x-auto px-4 pt-4">
        <Seg label="Evidence" value={view} onChange={setView} options={Object.entries(VIEWS).map(([value, [label]]) => ({ value, label }))} />
      </div>
      <View />
    </>
  )
}
