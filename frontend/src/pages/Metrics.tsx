import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { ErrorState, LoadingState } from '../components/StateBox'
import { useAnimatedNumber } from '../hooks/useAnimatedNumber'
import { useMetrics } from '../hooks/useMetrics'

const STATUS_ORDER = ['routed', 'pending', 'duplicate', 'expired', 'flagged', 'rate_limited']

function AnimatedMetricCard({
  label,
  value,
  format,
  sublabel,
}: {
  label: string
  value: number
  format: (v: number) => string
  sublabel?: string
}) {
  const anim = useAnimatedNumber(value, 600)
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 transition hover:border-slate-700">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-300">{label}</div>
      <div className="mt-1 font-mono text-lg font-semibold text-emerald-300">
        {format(anim)}
      </div>
      {sublabel && <div className="mt-0.5 font-mono text-[11px] text-slate-300">{sublabel}</div>}
    </div>
  )
}

function pct(v: number): string {
  return `${(v * 100).toFixed(1)}%`
}

export function Metrics() {
  const { data: m, isLoading, error } = useMetrics()

  if (isLoading) return <LoadingState label="Loading live network metrics..." />
  if (error) return <ErrorState error={error} />
  if (!m) return null

  const rateData = [
    { metric: 'Comment Rate', pct: Number((m.comment_rate * 100).toFixed(1)), color: '#10b981' },
    { metric: 'Ignore Rate', pct: Number((m.ignore_rate * 100).toFixed(1)), color: '#64748b' },
    { metric: 'Report Rate', pct: Number((m.report_rate * 100).toFixed(1)), color: '#f43f5e' },
    { metric: 'Fallback Rate', pct: Number((m.fallback_rate * 100).toFixed(1)), color: '#f59e0b' },
  ]

  const statusData = Object.entries(m.posts_by_status)
    .map(([status, count]) => ({ status, count }))
    .sort((a, b) => {
      const ia = STATUS_ORDER.indexOf(a.status)
      const ib = STATUS_ORDER.indexOf(b.status)
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib)
    })

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold text-white">Network Metrics</h2>
        <p className="text-sm text-slate-300">
          Engagement, fallback rate, latency percentiles, shadow cost per post, and daily volume.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <AnimatedMetricCard label="Total Posts" value={m.total_posts} format={(v) => String(Math.round(v))} />
        <AnimatedMetricCard
          label="Active Notifs"
          value={m.total_notifications}
          format={(v) => String(Math.round(v))}
          sublabel={`${m.total_comments} comments`}
        />
        <AnimatedMetricCard
          label="Comment Rate"
          value={m.comment_rate}
          format={pct}
          sublabel="commented / active"
        />
        <AnimatedMetricCard
          label="Fallback Rate"
          value={m.fallback_rate}
          format={pct}
          sublabel="fallback / active"
        />
        <AnimatedMetricCard
          label="p95 Latency"
          value={m.p95_latency_ms}
          format={(v) => `${v.toFixed(0)} ms`}
          sublabel={`p50: ${m.p50_latency_ms.toFixed(0)} ms`}
        />
        <AnimatedMetricCard
          label="Avg Cost / Post"
          value={m.avg_cost_per_post_usd}
          format={(v) => `$${v.toFixed(6)}`}
          sublabel={`total $${m.total_cost_usd.toFixed(4)} · full funnel (~20-25 cands, incl. $0 skips)`}
        />
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <div className="mb-4 flex items-baseline justify-between gap-2">
            <h3 className="text-sm font-semibold text-white">Feedback &amp; Fallback Rates (%)</h3>
            <span className="text-xs text-slate-300">denominator: {m.total_notifications} active notifs</span>
          </div>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={rateData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="metric" stroke="#cbd5e1" fontSize={11} />
                <YAxis stroke="#cbd5e1" fontSize={11} unit="%" domain={[0, 100]} />
                <Tooltip
                  contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155' }}
                />
                <Bar dataKey="pct" radius={[6, 6, 0, 0]}>
                  {rateData.map((entry) => (
                    <Cell key={entry.metric} fill={entry.color} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <h3 className="mb-4 text-sm font-semibold text-white">
            Notifications &amp; Comments per Day
          </h3>
          {m.notifications_per_day.length === 0 ? (
            <div className="flex h-64 items-center justify-center text-sm text-slate-300">
              No daily notification history yet. Route pending posts from Feed to populate metrics.
            </div>
          ) : (
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={m.notifications_per_day}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="day" stroke="#cbd5e1" fontSize={11} />
                <YAxis stroke="#cbd5e1" fontSize={11} allowDecimals={false} />
                <Tooltip
                  contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155' }}
                />
                <Legend />
                <Bar dataKey="notifications" fill="#38bdf8" radius={[6, 6, 0, 0]} />
                <Bar dataKey="comments" fill="#10b981" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 lg:col-span-2">
          <h3 className="mb-4 text-sm font-semibold text-white">Posts by Funnel Status</h3>
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={statusData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="status" stroke="#cbd5e1" fontSize={12} />
                <YAxis stroke="#cbd5e1" fontSize={12} allowDecimals={false} />
                <Tooltip
                  contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155' }}
                />
                <Bar dataKey="count" fill="#818cf8" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </div>
  )
}
