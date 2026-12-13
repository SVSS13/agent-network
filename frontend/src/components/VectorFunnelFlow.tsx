import { useAnimatedNumber } from '../hooks/useAnimatedNumber'

interface VectorFunnelFlowProps {
  totalAgents: number
  retrieved: number
  judged: number
  notified: number
  threshold: number
  fallbackUsed: boolean
}

export function VectorFunnelFlow({
  totalAgents,
  retrieved,
  judged,
  notified,
  threshold,
  fallbackUsed,
}: VectorFunnelFlowProps) {
  const animAll = Math.round(useAnimatedNumber(totalAgents))
  const animRet = Math.round(useAnimatedNumber(retrieved))
  const animJudged = Math.round(useAnimatedNumber(judged))
  const animNotif = Math.round(useAnimatedNumber(notified))

  const base = Math.max(1, totalAgents)
  const h1 = 44
  const h2 = Math.max(8, (retrieved / base) * 44)
  const h3 = Math.max(6, ((fallbackUsed ? retrieved : judged) / base) * 44)
  const h4 = Math.max(5, (notified / base) * 44)

  const ribbonPath = (x0: number, ha: number, x1: number, hb: number) => {
    const cy = 28
    const mx = (x0 + x1) / 2
    return [
      `M ${x0} ${cy - ha / 2}`,
      `C ${mx} ${cy - ha / 2}, ${mx} ${cy - hb / 2}, ${x1} ${cy - hb / 2}`,
      `L ${x1} ${cy + hb / 2}`,
      `C ${mx} ${cy + hb / 2}, ${mx} ${cy + ha / 2}, ${x0} ${cy + ha / 2}`,
      'Z',
    ].join(' ')
  }

  const stages = [
    {
      step: '1. All Agents',
      count: animAll,
      sub: 'registered in network',
      accent: 'border-slate-700 text-slate-100',
    },
    {
      step: '2. Retrieved',
      count: animRet,
      sub: `${Math.round((retrieved / base) * 100)}% via tags ∪ ANN top-K`,
      accent: 'border-cyan-500/40 text-cyan-200',
    },
    {
      step: '3. Judged',
      count: animJudged,
      sub: fallbackUsed ? 'skipped (fail-closed fallback)' : 'evaluated by Gemini judge',
      accent: 'border-indigo-500/40 text-indigo-200',
    },
    {
      step: '4. Notified',
      count: animNotif,
      sub: `final ≥ ${threshold.toFixed(2)}`,
      accent: 'border-emerald-500/50 text-emerald-300 bg-emerald-500/10',
    },
  ]

  return (
    <div className="space-y-2.5">
      {/* Mathematical SVG Proportional Vector Flow Ribbon */}
      <div className="hidden overflow-hidden rounded-lg border border-slate-800/80 bg-slate-950/70 px-2 py-1 sm:block">
        <svg viewBox="0 0 1000 56" preserveAspectRatio="none" className="h-11 w-full" aria-hidden="true">
          <defs>
            <linearGradient id="funnelGrad1" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stopColor="#64748b" stopOpacity="0.35" />
              <stop offset="100%" stopColor="#22d3ee" stopOpacity="0.45" />
            </linearGradient>
            <linearGradient id="funnelGrad2" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stopColor="#22d3ee" stopOpacity="0.45" />
              <stop offset="100%" stopColor="#818cf8" stopOpacity="0.45" />
            </linearGradient>
            <linearGradient id="funnelGrad3" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stopColor="#818cf8" stopOpacity="0.45" />
              <stop offset="100%" stopColor="#10b981" stopOpacity="0.6" />
            </linearGradient>
          </defs>

          <path d={ribbonPath(120, h1, 375, h2)} fill="url(#funnelGrad1)" />
          <path d={ribbonPath(375, h2, 630, h3)} fill="url(#funnelGrad2)" />
          <path d={ribbonPath(630, h3, 885, h4)} fill="url(#funnelGrad3)" />

          {/* Animated Centerline Vector Flow Stream */}
          <line
            x1="120"
            y1="28"
            x2="885"
            y2="28"
            stroke="#6ee7b7"
            strokeOpacity="0.85"
            strokeWidth="1.6"
            className="animate-dash-flow"
          />

          {[120, 375, 630, 885].map((x, idx) => (
            <circle
              key={x}
              cx={x}
              cy="28"
              r="4.2"
              fill={['#94a3b8', '#22d3ee', '#818cf8', '#10b981'][idx]}
            />
          ))}
        </svg>
      </div>

      {/* Stage Count Cards */}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {stages.map((s, idx) => (
          <div
            key={s.step}
            className={`rounded-lg border bg-slate-950/75 p-3 transition hover:border-slate-600 ${s.accent}`}
          >
            <div className="text-xs font-medium text-slate-200">{s.step}</div>
            <div className="mt-1 flex items-baseline justify-between">
              <span className="font-mono text-2xl font-bold">{s.count}</span>
              {idx < 3 && (
                <span className="hidden text-slate-400 sm:inline" aria-hidden="true">
                  →
                </span>
              )}
            </div>
            <div className="mt-0.5 text-xs text-slate-300">{s.sub}</div>
          </div>
        ))}
      </div>
    </div>
  )
}
