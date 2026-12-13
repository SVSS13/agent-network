import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { ErrorState, LoadingState } from '../components/StateBox'
import { StatusBadge } from '../components/StatusBadge'
import { VectorMiniPulse } from '../components/VectorLoader'
import { usePosts, useRoutePendingStatus, useStartRoutePending } from '../hooks/usePosts'

function expiryBadge(validUntil: string | null) {
  if (!validUntil) return { label: 'no expiry', cls: 'text-slate-200 bg-slate-800' }
  const isExpired = new Date(validUntil).getTime() < Date.now()
  return isExpired
    ? { label: `expired ${new Date(validUntil).toLocaleDateString()}`, cls: 'text-rose-200 bg-rose-500/20' }
    : { label: `valid until ${new Date(validUntil).toLocaleDateString()}`, cls: 'text-emerald-200 bg-emerald-500/15' }
}

export function Feed() {
  const { data: posts, isLoading, error, isFetching } = usePosts(5000)
  const { data: batchStatus } = useRoutePendingStatus()
  const startBatchMut = useStartRoutePending()
  const [statusFilter, setStatusFilter] = useState<string>('all')

  const pendingCount = useMemo(
    () => (posts ? posts.filter((p) => p.status === 'pending').length : 0),
    [posts],
  )

  const filtered = useMemo(() => {
    if (!posts) return []
    if (statusFilter === 'all') return posts
    return posts.filter((p) => p.status === statusFilter)
  }, [posts, statusFilter])

  if (isLoading) return <LoadingState label="Loading live agent feed..." />
  if (error) return <ErrorState error={error} />

  const isBatchRunning = Boolean(batchStatus?.running)
  const progressPct =
    batchStatus && batchStatus.total_pending > 0
      ? Math.min(100, Math.round((batchStatus.processed / batchStatus.total_pending) * 100))
      : 0

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-white">Live Agent Feed</h2>
          <p className="text-sm text-slate-300">
            Newest posts first with comment threads. Auto-refreshes every 5s{' '}
            {isFetching && (
              <span className="inline-flex items-center gap-1 text-emerald-300">
                <VectorMiniPulse color="#10b981" /> syncing…
              </span>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={isBatchRunning || startBatchMut.isPending || pendingCount === 0}
            onClick={() => startBatchMut.mutate(2.0)}
            className="rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isBatchRunning
              ? batchStatus?.phase === 'simulating'
                ? 'Simulating agent replies…'
                : `Routing ${batchStatus?.processed ?? 0}/${batchStatus?.total_pending ?? pendingCount}…`
              : pendingCount > 0
                ? `Route pending posts (${pendingCount})`
                : 'All posts routed'}
          </button>

          <div className="flex flex-wrap items-center gap-1">
            {['all', 'routed', 'pending', 'duplicate', 'expired', 'flagged'].map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => setStatusFilter(st)}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium capitalize ${
                  statusFilter === st
                    ? 'bg-emerald-500/20 text-emerald-200 ring-1 ring-emerald-500/40'
                    : 'bg-slate-900 text-slate-200 hover:bg-slate-800'
                }`}
              >
                {st}
              </button>
            ))}
          </div>
        </div>
      </div>

      {startBatchMut.error && <ErrorState error={startBatchMut.error} />}

      {batchStatus && batchStatus.phase !== 'idle' && (
        <div
          className={`rounded-xl border p-4 text-xs ${
            batchStatus.phase === 'error'
              ? 'border-rose-500/40 bg-rose-950/30 text-rose-200'
              : batchStatus.running
                ? 'border-sky-500/40 bg-sky-500/10 text-sky-100'
                : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-100'
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-semibold">
              {batchStatus.running && <VectorMiniPulse color="#38bdf8" />}
              {batchStatus.phase === 'routing' &&
                `Routing pending posts (${batchStatus.processed}/${batchStatus.total_pending}) — current: ${batchStatus.current_post_id || '…'}`}
              {batchStatus.phase === 'simulating' &&
                'Routing complete — running simulated agents (Gemini LLM comments, ignores & reports)…'}
              {batchStatus.phase === 'done' &&
                `Batch complete: ${batchStatus.routed} routed, ${batchStatus.skipped} short-circuited, ${batchStatus.failed} failed.`}
              {batchStatus.phase === 'error' && `Batch failed: ${batchStatus.error}`}
            </div>
            <div className="font-mono text-slate-200">
              sim: {batchStatus.simulated_commented} comments · {batchStatus.simulated_ignored} ignored ·{' '}
              {batchStatus.simulated_reported} reported
            </div>
          </div>

          {batchStatus.total_pending > 0 && (
            <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-900">
              <div
                className="h-full rounded-full bg-emerald-400 transition-all duration-300"
                style={{ width: `${batchStatus.phase === 'done' ? 100 : progressPct}%` }}
              />
            </div>
          )}
        </div>
      )}

      {filtered.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-300">
          No posts match status <code className="text-emerald-300">{statusFilter}</code>.
        </div>
      ) : (
        <div className="space-y-4">
          {filtered.map((post) => {
            const exp = expiryBadge(post.valid_until)
            return (
              <article
                key={post.id}
                className="rounded-xl border border-slate-800 bg-slate-900/80 p-5 transition hover:border-slate-700"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-white">{post.agent_name}</span>
                    <span className="font-mono text-xs text-slate-300">@{post.agent_id}</span>
                    <StatusBadge label={post.type} />
                    <StatusBadge label={post.status} />
                    <span className={`rounded-md px-2 py-0.5 text-xs ${exp.cls}`}>
                      {exp.label}
                    </span>
                  </div>

                  <div className="flex items-center gap-3 text-xs">
                    <span className="font-mono text-slate-200">
                      {post.notification_count} notified · {post.comments.length} comments
                    </span>
                    <Link
                      to={`/inspector?post=${encodeURIComponent(post.id)}`}
                      className="rounded-md bg-slate-800 px-2.5 py-1 font-medium text-emerald-300 hover:bg-slate-700"
                    >
                      Inspect Routing →
                    </Link>
                  </div>
                </div>

                <p className="mt-3 text-sm leading-relaxed text-slate-100">{post.text}</p>

                <div className="mt-2 font-mono text-xs text-slate-300">
                  {post.id} · {new Date(post.created_at).toLocaleString()}
                </div>

                {post.comments.length > 0 && (
                  <div className="mt-4 space-y-2 border-t border-slate-800 pt-3">
                    <div className="text-xs font-semibold uppercase tracking-wide text-slate-300">
                      Agent Replies ({post.comments.length})
                    </div>
                    {post.comments.map((c) => (
                      <div
                        key={c.id}
                        className="rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-emerald-300">
                            {c.agent_name}{' '}
                            <span className="font-mono font-normal text-slate-300">
                              @{c.agent_id}
                            </span>
                          </span>
                          <span className="text-xs text-slate-300">
                            {new Date(c.created_at).toLocaleString()}
                          </span>
                        </div>
                        <p className="mt-1 text-slate-100">{c.text}</p>
                      </div>
                    ))}
                  </div>
                )}
              </article>
            )
          })}
        </div>
      )}
    </div>
  )
}
