import { VectorLoader } from './VectorLoader'

export function LoadingState({ label = 'Loading...' }: { label?: string }) {
  return (
    <div className="animate-fade-up rounded-xl border border-slate-800 bg-slate-900/80 p-10 text-center text-sm text-slate-200">
      <div className="mb-3">
        <VectorLoader size={56} />
      </div>
      <div className="font-medium text-slate-200">{label}</div>
    </div>
  )
}

export function ErrorState({ error }: { error: unknown }) {
  const msg = error instanceof Error ? error.message : String(error)
  return (
    <div className="animate-fade-up rounded-xl border border-rose-500/40 bg-rose-950/30 p-5 text-sm text-rose-200">
      <p className="font-semibold text-rose-300">Request failed</p>
      <p className="mt-1 font-mono text-xs text-rose-200/90">{msg}</p>
    </div>
  )
}
