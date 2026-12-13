import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import type { RoutingCandidateBreakdown } from '../api/types'
import { ErrorState, LoadingState } from '../components/StateBox'
import { StatusBadge } from '../components/StatusBadge'
import { VectorCosineArc } from '../components/VectorCosineArc'
import { VectorFunnelFlow } from '../components/VectorFunnelFlow'
import { VectorRoutingGlobe } from '../components/VectorRoutingGlobe'
import { useAgents } from '../hooks/useAgents'
import { usePostRouting, usePosts } from '../hooks/usePosts'

type DecisionFilter = 'judged' | 'accepted' | 'rejected' | 'all'

function ScoreBar({
  value,
  threshold,
  colorClass = 'bg-emerald-400',
}: {
  value: number | null
  threshold?: number
  colorClass?: string
}) {
  if (value === null || value === undefined) {
    return <span className="font-mono text-xs text-slate-400">—</span>
  }
  const pct = Math.max(0, Math.min(100, value * 100))
  const threshPct = threshold !== undefined ? Math.max(0, Math.min(100, threshold * 100)) : null
  const isAbove = threshold !== undefined ? value >= threshold : true

  return (
    <div className="flex items-center gap-2 min-w-[92px]">
      <div className="relative h-2 w-14 overflow-visible rounded-full bg-slate-800">
        <div
          className={`h-full rounded-full ${isAbove ? colorClass : 'bg-slate-500'}`}
          style={{ width: `${pct}%` }}
        />
        {threshPct !== null && (
          <div
            title={`Threshold: ${threshold!.toFixed(2)}`}
            className="absolute -top-0.5 h-3 w-0.5 bg-amber-300"
            style={{ left: `${threshPct}%` }}
          />
        )}
      </div>
      <span className="font-mono text-xs text-slate-100">{value.toFixed(2)}</span>
    </div>
  )
}

function isAcceptedDecision(decision: string): boolean {
  return ['accepted', 'fallback', 'explore'].includes(decision)
}

function isJudgedOrAcceptedRow(d: RoutingCandidateBreakdown): boolean {
  return ['enqueue', 'policy', 'score', 'validator', 'judge'].includes(d.stage)
}

export function RoutingInspector() {
  const [searchParams, setSearchParams] = useSearchParams()
  const { data: posts, isLoading: postsLoading, error: postsError } = usePosts(10000)
  const { data: agents } = useAgents()

  const defaultPostId = useMemo(() => {
    const param = searchParams.get('post')
    if (param) return param
    if (!posts || posts.length === 0) return null
    const swiggy = posts.find((p) => p.id === 'post_01')
    if (swiggy) return swiggy.id
    const firstRouted = posts.find((p) => p.status !== 'pending')
    return (firstRouted || posts[0]).id
  }, [posts, searchParams])

  const [filter, setFilter] = useState<DecisionFilter>('judged')
  const [agentQuery, setAgentQuery] = useState('')
  const [expandOutsideTopK, setExpandOutsideTopK] = useState(false)
  const [whyAgentId, setWhyAgentId] = useState('bajaj_auto')

  const {
    data: inspector,
    isLoading: inspLoading,
    error: inspError,
  } = usePostRouting(defaultPostId)

  const outsideTopKRows = useMemo(
    () => (inspector ? inspector.decisions.filter((d) => d.rule === 'outside_ann_top_k') : []),
    [inspector],
  )

  const mainRows = useMemo(() => {
    if (!inspector) return []
    const q = agentQuery.trim().toLowerCase()
    return inspector.decisions.filter((d) => {
      if (d.rule === 'outside_ann_top_k') return false

      if (filter === 'judged' && !isJudgedOrAcceptedRow(d)) {
        return false
      }
      if (filter === 'accepted' && !isAcceptedDecision(d.decision)) {
        return false
      }
      if (filter === 'rejected' && d.decision !== 'rejected') {
        return false
      }
      if (q) {
        const hay = `${d.agent_id || ''} ${d.agent_name || ''} ${d.rule} ${d.matched_interest || ''}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [inspector, filter, agentQuery])

  const filteredOutsideTopK = useMemo(() => {
    const q = agentQuery.trim().toLowerCase()
    if (!q) return outsideTopKRows
    return outsideTopKRows.filter((d) =>
      `${d.agent_id || ''} ${d.agent_name || ''} ${d.rule}`.toLowerCase().includes(q),
    )
  }, [outsideTopKRows, agentQuery])

  const whyDecision = useMemo(() => {
    if (!inspector || !whyAgentId) return null
    const matches = inspector.decisions.filter((d) => d.agent_id === whyAgentId)
    if (matches.length > 0) {
      // Decisions are already sorted with final stage (enqueue/policy/score) first
      return matches[0]
    }
    return null
  }, [inspector, whyAgentId])

  const whyAgentName = useMemo(() => {
    const found = (agents || []).find((a) => a.id === whyAgentId)
    return found ? `${found.name} (@${found.id})` : whyAgentId
  }, [agents, whyAgentId])

  if (postsLoading) return <LoadingState label="Loading posts for Routing Inspector..." />
  if (postsError) return <ErrorState error={postsError} />

  const showCollapsedRow =
    filteredOutsideTopK.length > 0 && filter !== 'accepted'

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold text-white">Routing Inspector</h2>
          <p className="text-sm text-slate-300">
            Trace the funnel from all registered agents to final notifications, with per-stage scores and rejection rules.
          </p>
        </div>

        <div className="w-full sm:w-96">
          <label className="mb-1 block text-xs font-medium text-slate-300">Select Post</label>
          <select
            value={defaultPostId || ''}
            onChange={(e) => {
              setSearchParams({ post: e.target.value })
              setExpandOutsideTopK(false)
            }}
            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
          >
            {(posts || []).map((p) => (
              <option key={p.id} value={p.id}>
                [{p.status}] {p.id} ({p.agent_id}): {p.text.slice(0, 62)}
              </option>
            ))}
          </select>
        </div>
      </div>

      {inspLoading && <LoadingState label="Loading routing decisions..." />}
      {inspError && <ErrorState error={inspError} />}

      {inspector && (
        <>
          {/* Post & Telemetry Cards */}
          <section className="rounded-xl border border-slate-800 bg-slate-900/80 p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-sm font-semibold text-emerald-300">
                  {inspector.post.id}
                </span>
                <span className="text-sm font-medium text-slate-100">
                  {inspector.post.agent_name} ({inspector.post.agent_id})
                </span>
                <StatusBadge label={inspector.post.type} />
                <StatusBadge label={inspector.post.status} />
                {inspector.fallback_used && <StatusBadge label="fallback" />}
              </div>
              {inspector.skip_reason && (
                <span className="rounded-md bg-amber-500/15 px-2.5 py-1 font-mono text-xs text-amber-200">
                  skip: {inspector.skip_reason}
                </span>
              )}
            </div>

            <p className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 text-sm text-slate-100">
              {inspector.post.text}
            </p>

            {/* Proportional Mathematical SVG Funnel Flow */}
            <VectorFunnelFlow
              totalAgents={inspector.total_agents}
              retrieved={inspector.candidates_retrieved}
              judged={inspector.judged_count}
              notified={inspector.notifications_created}
              threshold={inspector.threshold}
              fallbackUsed={inspector.fallback_used}
            />

            {/* Interactive 3D Embedding Hypersphere Projection */}
            {inspector.decisions.some((d) => d.agent_id) && (
              <VectorRoutingGlobe
                postId={inspector.post.id}
                posterAgentId={inspector.post.agent_id}
                decisions={inspector.decisions}
                threshold={inspector.threshold}
                selectedAgentId={whyAgentId}
                onSelectAgent={(aid) => setWhyAgentId(aid)}
              />
            )}

            {/* Model / Prompt / Tokens / Cost / Latency Cards */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="text-xs font-medium text-slate-300">Model / Prompt</div>
                <div className="mt-1 font-mono text-xs text-slate-100">
                  {inspector.model_version || '—'}
                </div>
                <div className="font-mono text-xs text-slate-300">
                  {inspector.prompt_version || '—'}
                </div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="text-xs font-medium text-slate-300">Threshold</div>
                <div className="mt-1 font-mono text-sm font-semibold text-amber-300">
                  {inspector.threshold.toFixed(2)}
                </div>
                <div className="text-xs text-slate-300">marked on bars</div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="text-xs font-medium text-slate-300">Tokens</div>
                <div className="mt-1 font-mono text-xs text-slate-100">
                  {inspector.prompt_tokens} in / {inspector.output_tokens} out
                </div>
                <div className="font-mono text-xs text-slate-300">
                  {inspector.thoughts_tokens} think · {inspector.cache_hits} cache
                </div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="text-xs font-medium text-slate-300">Shadow Cost</div>
                <div className="mt-1 font-mono text-sm font-semibold text-slate-100">
                  ${inspector.estimated_cost_usd.toFixed(6)}
                </div>
                <div className="text-xs text-slate-300">free tier ($0 billed)</div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="text-xs font-medium text-slate-300">Latency</div>
                <div className="mt-1 font-mono text-sm font-semibold text-slate-100">
                  {inspector.latency_ms.toFixed(1)} ms
                </div>
                <div className="text-xs text-slate-300">
                  fallback: {inspector.fallback_used ? 'YES' : 'no'}
                </div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <div className="text-xs font-medium text-slate-300">Matched Tags</div>
                <div className="mt-1 flex flex-wrap gap-1">
                  {inspector.matched_post_tags.length > 0 ? (
                    inspector.matched_post_tags.map((t) => (
                      <span
                        key={t}
                        className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] text-indigo-200"
                      >
                        {t}
                      </span>
                    ))
                  ) : (
                    <span className="text-xs text-slate-300">none</span>
                  )}
                </div>
              </div>
            </div>
          </section>

          {/* "Why not this agent?" Diagnostic Selector */}
          <section className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h3 className="text-sm font-semibold text-white">Why not this agent?</h3>
                <p className="text-xs text-slate-300">
                  Pick any agent in the network to see its similarity score, which stage stopped (or notified) it, and the exact rule.
                </p>
              </div>
              <select
                value={whyAgentId}
                onChange={(e) => setWhyAgentId(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 focus:border-emerald-500 focus:outline-none sm:w-72"
              >
                {(agents || []).map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} ({a.id})
                  </option>
                ))}
              </select>
            </div>

            <div className="mt-3 rounded-lg border border-slate-800 bg-slate-950/80 p-3.5 text-xs">
              {inspector.post.status === 'pending' ? (
                <p className="text-slate-300">
                  This post is still <code className="text-amber-300">pending</code> and has not run through the routing pipeline yet.
                </p>
              ) : inspector.skip_reason ? (
                <p className="text-slate-200">
                  <strong className="text-white">{whyAgentName}</strong> was never evaluated because the entire post short-circuited before retrieval with rule{' '}
                  <code className="rounded bg-slate-800 px-1.5 py-0.5 text-amber-300">
                    {inspector.skip_reason}
                  </code>
                  .
                </p>
              ) : whyDecision ? (
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-white">{whyAgentName}</span>
                      <StatusBadge label={whyDecision.decision} />
                      <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-slate-200">
                        stage: {whyDecision.stage}
                      </span>
                      <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-amber-200">
                        rule: {whyDecision.rule}
                      </span>
                    </div>
                    <p className="text-slate-200">
                      {whyDecision.matched_interest && (
                        <span className="mr-2 font-medium text-emerald-300">
                          Matched: “{whyDecision.matched_interest}”.
                        </span>
                      )}
                      {whyDecision.reason ||
                        whyDecision.detail ||
                        (whyDecision.rule === 'outside_ann_top_k'
                          ? `Cosine similarity (${whyDecision.sim_score?.toFixed(4) ?? '—'}) ranked outside the top-K ANN cutoff and matched no explicit tag subscription, so it was pruned before calling the LLM judge.`
                          : `Stopped at stage "${whyDecision.stage}" by rule "${whyDecision.rule}".`)}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-4">
                    <VectorCosineArc
                      similarity={whyDecision.sim_score}
                      threshold={inspector.threshold}
                      label="cos(p, a)"
                    />
                    {whyDecision.final_score !== null && (
                      <div>
                        <div className="mb-1 text-[11px] text-slate-300">
                          Final (t={inspector.threshold.toFixed(2)})
                        </div>
                        <ScoreBar
                          value={whyDecision.final_score}
                          threshold={inspector.threshold}
                          colorClass="bg-emerald-400"
                        />
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                <p className="text-slate-300">
                  No decision log entry recorded for <strong className="text-white">{whyAgentName}</strong> on this post (it may have been registered after this post was routed).
                </p>
              )}
            </div>
          </section>

          {/* Candidate Decision Table */}
          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-1.5">
                {(
                  [
                    { id: 'judged', label: 'Accepted & Judged' },
                    { id: 'accepted', label: 'Accepted Only' },
                    { id: 'rejected', label: 'Rejected' },
                    { id: 'all', label: 'All Stages' },
                  ] as { id: DecisionFilter; label: string }[]
                ).map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setFilter(tab.id)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                      filter === tab.id
                        ? 'bg-emerald-500/20 text-emerald-200 ring-1 ring-emerald-500/40'
                        : 'bg-slate-900 text-slate-200 hover:bg-slate-800'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
                <span className="ml-2 text-xs text-slate-300">
                  {mainRows.length} rows shown
                  {outsideTopKRows.length > 0 && ` (+ ${outsideTopKRows.length} collapsed outside_ann_top_k)`}
                </span>
              </div>

              <input
                type="search"
                value={agentQuery}
                onChange={(e) => setAgentQuery(e.target.value)}
                placeholder="Filter by agent, rule, or interest..."
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none sm:w-72"
              />
            </div>

            {mainRows.length === 0 && !showCollapsedRow ? (
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-300">
                No routing decisions match this filter.
                {inspector.post.status === 'pending' && (
                  <>
                    {' '}
                    Use &ldquo;Route pending posts&rdquo; on the Feed page or run{' '}
                    <code className="text-emerald-300">make route-all</code>.
                  </>
                )}
              </div>
            ) : (
              <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
                <table className="min-w-full divide-y divide-slate-800 text-left text-xs">
                  <thead className="bg-slate-900 text-[11px] uppercase tracking-wider text-slate-300">
                    <tr>
                      <th className="px-3 py-2.5">Agent</th>
                      <th className="px-3 py-2.5">Source</th>
                      <th className="px-3 py-2.5">Sim</th>
                      <th className="px-3 py-2.5">LLM</th>
                      <th className="px-3 py-2.5">Eng</th>
                      <th className="px-3 py-2.5">Final (t={inspector.threshold.toFixed(2)})</th>
                      <th className="px-3 py-2.5">Decision &amp; Rule</th>
                      <th className="px-3 py-2.5">Matched Interest / Reason</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {mainRows.map((d, idx) => (
                      <tr
                        key={`${d.agent_id || 'post'}-${d.stage}-${idx}`}
                        className="hover:bg-slate-800/50"
                      >
                        <td className="px-3 py-2.5 align-top whitespace-nowrap">
                          <div className="font-medium text-slate-100">
                            {d.agent_name || d.agent_id || '(post-level)'}
                          </div>
                          {d.agent_id && (
                            <div className="font-mono text-xs text-slate-300">{d.agent_id}</div>
                          )}
                        </td>
                        <td className="px-3 py-2.5 align-top whitespace-nowrap">
                          {d.candidate_source ? (
                            <StatusBadge label={d.candidate_source} />
                          ) : (
                            <span className="text-slate-400">—</span>
                          )}
                        </td>
                        <td className="px-3 py-2.5 align-top">
                          <ScoreBar value={d.sim_score} colorClass="bg-cyan-400" />
                        </td>
                        <td className="px-3 py-2.5 align-top">
                          <ScoreBar
                            value={d.llm_score}
                            threshold={inspector.threshold}
                            colorClass="bg-indigo-400"
                          />
                        </td>
                        <td className="px-3 py-2.5 align-top">
                          <ScoreBar value={d.engagement_score} colorClass="bg-sky-400" />
                        </td>
                        <td className="px-3 py-2.5 align-top">
                          <ScoreBar
                            value={d.final_score}
                            threshold={inspector.threshold}
                            colorClass="bg-emerald-400"
                          />
                        </td>
                        <td className="px-3 py-2.5 align-top whitespace-nowrap">
                          <div className="flex items-center gap-1.5">
                            <StatusBadge label={d.decision} />
                            <span className="font-mono text-xs text-slate-200">{d.rule}</span>
                          </div>
                          <div className="mt-0.5 text-[11px] text-slate-300">stage: {d.stage}</div>
                        </td>
                        <td className="max-w-md px-3 py-2.5 align-top">
                          {d.matched_interest && (
                            <div className="font-medium text-emerald-300">
                              “{d.matched_interest}”
                            </div>
                          )}
                          {d.reason && <div className="text-slate-200">{d.reason}</div>}
                          {!d.reason && d.detail && (
                            <div className="text-slate-300">{d.detail}</div>
                          )}
                        </td>
                      </tr>
                    ))}

                    {showCollapsedRow && (
                      <>
                        <tr className="bg-slate-950/80">
                          <td colSpan={8} className="px-3 py-2.5">
                            <button
                              type="button"
                              onClick={() => setExpandOutsideTopK((v) => !v)}
                              className="flex w-full items-center justify-between text-left text-xs font-medium text-slate-200 hover:text-emerald-300"
                            >
                              <span>
                                {expandOutsideTopK ? '▾' : '▸'}{' '}
                                <strong>{filteredOutsideTopK.length}</strong> agents pruned at
                                retrieval (<code className="text-amber-300">outside_ann_top_k</code>,
                                no LLM call spent)
                              </span>
                              <span className="text-slate-300 underline">
                                {expandOutsideTopK ? 'Collapse' : 'Expand'}
                              </span>
                            </button>
                          </td>
                        </tr>
                        {expandOutsideTopK &&
                          filteredOutsideTopK.map((d, idx) => (
                            <tr
                              key={`outside-${d.agent_id}-${idx}`}
                              className="bg-slate-950/40 hover:bg-slate-800/40"
                            >
                              <td className="px-3 py-2 align-top whitespace-nowrap">
                                <div className="font-medium text-slate-200">
                                  {d.agent_name || d.agent_id}
                                </div>
                                <div className="font-mono text-xs text-slate-300">{d.agent_id}</div>
                              </td>
                              <td className="px-3 py-2 align-top">
                                <StatusBadge label="none" />
                              </td>
                              <td className="px-3 py-2 align-top">
                                <ScoreBar value={d.sim_score} colorClass="bg-cyan-400" />
                              </td>
                              <td className="px-3 py-2 align-top text-slate-400">—</td>
                              <td className="px-3 py-2 align-top text-slate-400">—</td>
                              <td className="px-3 py-2 align-top text-slate-400">—</td>
                              <td className="px-3 py-2 align-top whitespace-nowrap">
                                <div className="flex items-center gap-1.5">
                                  <StatusBadge label={d.decision} />
                                  <span className="font-mono text-xs text-slate-200">{d.rule}</span>
                                </div>
                                <div className="mt-0.5 text-[11px] text-slate-300">
                                  stage: retrieve
                                </div>
                              </td>
                              <td className="px-3 py-2 align-top text-slate-300">
                                Pruned before LLM judge (outside top-K ANN similarity &amp; no matching tag subscription).
                              </td>
                            </tr>
                          ))}
                      </>
                    )}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}
