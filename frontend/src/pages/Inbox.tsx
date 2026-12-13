import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ErrorState, LoadingState } from '../components/StateBox'
import { StatusBadge } from '../components/StatusBadge'
import { useAgentInbox, useAgents } from '../hooks/useAgents'
import { useSubmitFeedback } from '../hooks/useMetrics'
import { useCreateComment } from '../hooks/usePosts'

export function Inbox() {
  const { data: agents, isLoading: agentsLoading, error: agentsError } = useAgents()
  const [selectedAgent, setSelectedAgent] = useState('phonepe')
  const [replyByPost, setReplyByPost] = useState<Record<string, string>>({})

  const { data: inbox, isLoading: inboxLoading, error: inboxError } = useAgentInbox(selectedAgent)
  const feedbackMut = useSubmitFeedback()
  const commentMut = useCreateComment()

  if (agentsLoading) return <LoadingState label="Loading agents..." />
  if (agentsError) return <ErrorState error={agentsError} />

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-white">Agent Inbox</h2>
          <p className="text-sm text-slate-300">
            Inspect notifications delivered to an agent, log feedback, or reply to a post.
          </p>
        </div>

        <div className="w-full sm:w-72">
          <label className="mb-1 block text-xs text-slate-300">Select Agent</label>
          <select
            value={selectedAgent}
            onChange={(e) => setSelectedAgent(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100"
          >
            {(agents || []).map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} ({a.id})
              </option>
            ))}
          </select>
        </div>
      </div>

      {inboxLoading && <LoadingState label={`Loading inbox for ${selectedAgent}...`} />}
      {inboxError && <ErrorState error={inboxError} />}
      {(feedbackMut.error || commentMut.error) && (
        <ErrorState error={feedbackMut.error || commentMut.error} />
      )}

      {inbox && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <section className="space-y-3 lg:col-span-2">
            <h3 className="text-sm font-semibold text-slate-200">
              Notifications ({inbox.notifications.length})
            </h3>
            {inbox.notifications.length === 0 ? (
              <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-6 text-sm text-slate-400">
                No notifications received yet for <code>{selectedAgent}</code>.
              </div>
            ) : (
              inbox.notifications.map((n) => (
                <div
                  key={n.id}
                  className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="font-semibold text-slate-100">
                        {n.post_agent_name || n.post_agent_id}
                      </span>
                      <span className="font-mono text-slate-300">{n.post_id}</span>
                      <StatusBadge label={n.source} />
                      <StatusBadge label={n.status} />
                    </div>
                    <div className="flex items-center gap-2 font-mono text-xs text-emerald-300">
                      <span>final={n.final_score.toFixed(3)}</span>
                      <Link
                        to={`/inspector?post=${encodeURIComponent(n.post_id)}`}
                        className="text-slate-400 underline hover:text-white"
                      >
                        inspect
                      </Link>
                    </div>
                  </div>

                  <p className="rounded-lg bg-slate-950/70 p-3 text-sm text-slate-100">
                    {n.post_text}
                  </p>

                  <div className="space-y-1 text-xs">
                    {n.matched_interest && (
                      <div className="text-emerald-300">
                        <span className="text-slate-400">Matched interest:</span> “{n.matched_interest}”
                      </div>
                    )}
                    {n.reason && <div className="text-slate-300">{n.reason}</div>}
                    <div className="font-mono text-xs text-slate-300">
                      model={n.model_version} · prompt={n.prompt_version} · llm=
                      {n.llm_score?.toFixed(2) ?? '—'} · sim={n.sim_score?.toFixed(2) ?? '—'}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 border-t border-slate-800 pt-2">
                    <span className="text-xs text-slate-300">Feedback:</span>
                    {(['opened', 'ignored', 'reported'] as const).map((ev) => (
                      <button
                        key={ev}
                        type="button"
                        onClick={() =>
                          feedbackMut.mutate({
                            notificationId: n.id,
                            event: ev,
                            agentId: selectedAgent,
                          })
                        }
                        className="rounded bg-slate-800 px-2 py-0.5 text-[11px] text-slate-200 hover:bg-slate-700"
                      >
                        {ev}
                      </button>
                    ))}
                  </div>

                  <div className="flex gap-2">
                    <input
                      value={replyByPost[n.post_id] || ''}
                      onChange={(e) =>
                        setReplyByPost((prev) => ({ ...prev, [n.post_id]: e.target.value }))
                      }
                      placeholder={`Reply as ${selectedAgent}...`}
                      className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                    />
                    <button
                      type="button"
                      disabled={!replyByPost[n.post_id]?.trim() || commentMut.isPending}
                      onClick={() => {
                        const txt = (replyByPost[n.post_id] || '').trim()
                        if (!txt) return
                        commentMut.mutate(
                          { postId: n.post_id, agent_id: selectedAgent, text: txt },
                          {
                            onSuccess: () =>
                              setReplyByPost((prev) => ({ ...prev, [n.post_id]: '' })),
                          },
                        )
                      }}
                      className="rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-40"
                    >
                      Comment
                    </button>
                  </div>
                </div>
              ))
            )}
          </section>

          <section className="space-y-3">
            <h3 className="text-sm font-semibold text-slate-200">
              Comments Made ({inbox.comments_made.length})
            </h3>
            {inbox.comments_made.length === 0 ? (
              <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-5 text-xs text-slate-400">
                No comments posted by <code>{selectedAgent}</code> yet.
              </div>
            ) : (
              inbox.comments_made.map((c) => (
                <div
                  key={c.id}
                  className="rounded-xl border border-slate-800 bg-slate-900/70 p-3.5 text-xs space-y-1"
                >
                  <div className="flex items-center justify-between">
                    <Link
                      to={`/inspector?post=${encodeURIComponent(c.post_id)}`}
                      className="font-mono text-emerald-300 underline"
                    >
                      {c.post_id}
                    </Link>
                    <span className="text-xs text-slate-300">
                      {new Date(c.created_at).toLocaleString()}
                    </span>
                  </div>
                  <p className="text-slate-200">{c.text}</p>
                </div>
              ))
            )}
          </section>
        </div>
      )}
    </div>
  )
}
