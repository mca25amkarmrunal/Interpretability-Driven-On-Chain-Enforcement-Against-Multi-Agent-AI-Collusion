import { Check, Seg } from './ui.jsx'

export default function Transport({ playing, onToggle, onPrev, onNext, speed, setSpeed, index, n, roundLabel, lastLabel, onScrub, truth, setTruth, disabled, simple }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 bg-surface px-4 py-2" role="group" aria-label="Playback">
      <div className="flex items-center gap-2">
        <button className="btn btn-primary w-20" onClick={onToggle} disabled={disabled} aria-keyshortcuts="Space">
          {playing ? 'Pause' : 'Play'}
        </button>
        {!simple && <>
        <button className="btn" onClick={onPrev} disabled={disabled || index <= 0} aria-label="Step back one round" aria-keyshortcuts="ArrowLeft">
          Back
        </button>
        <button className="btn" onClick={onNext} disabled={disabled || index >= n - 1} aria-label="Step forward one round" aria-keyshortcuts="ArrowRight">
          Next
        </button>
        </>}
      </div>
      {!simple && <Seg label="Speed" value={speed} onChange={setSpeed} options={[1, 2, 4].map((s) => ({ value: s, label: `${s}x` }))} />}
      <div className="flex min-w-48 flex-1 items-center gap-3">
        <input
          type="range"
          className="min-w-0 flex-1"
          min="0"
          max={Math.max(0, n - 1)}
          step="1"
          value={index}
          disabled={disabled}
          onChange={(e) => onScrub(Number(e.target.value))}
          aria-label="Round"
          aria-valuetext={`Round ${roundLabel}`}
        />
        <span className="mono w-32 shrink-0 whitespace-nowrap text-right text-[13px] text-ink">
          <span className="text-ink-3">Round </span>
          {roundLabel}
          <span className="text-ink-3"> / {lastLabel}</span>
        </span>
      </div>
      {!simple && (
        <Check checked={truth} onChange={setTruth}>
          Show ground truth
        </Check>
      )}
    </div>
  )
}
