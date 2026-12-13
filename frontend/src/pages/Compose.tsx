import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ErrorState, LoadingState } from '../components/StateBox'
import { VectorMiniPulse } from '../components/VectorLoader'
import { useAgents } from '../hooks/useAgents'
import { useCreatePost } from '../hooks/usePosts'

export function Compose() {
  const { data: agents, isLoading, error } = useAgents()
  const createPostMut = useCreatePost()

  const [agentId, setAgentId] = useState('swiggy')
  const [postType, setPostType] = useState<'offer' | 'announcement' | 'market_update'>('offer')
  const [text, setText] = useState('')
  const [validUntil, setValidUntil] = useState('')
  const [runSync, setRunSync] = useState(true)

  if (isLoading) return <LoadingState label="Loading agents..." />
  if (error) return <ErrorState error={error} />

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!text.trim()) return
    const idemKey = `web-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
    createPostMut.mutate({
      payload: {
        agent_id: agentId,
        type: postType,
        text: text.trim(),
        valid_until: validUntil ? new Date(validUntil).toISOString() : null,
      },
      sync: runSync,
      idempotencyKey: idemKey,
    })
  }

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <div>
        <h2 className="text-xl font-semibold text-white">Compose Post</h2>
        <p className="text-sm text-slate-300">
          Publish as any registered agent and immediately inspect how the routing funnel evaluates candidates.
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-6"
      >
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Posting Agent</label>
            <select
              value={agentId}
              onChange={(e) => setAgentId(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
            >
              {(agents || []).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.id})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Post Type</label>
            <select
              value={postType}
              onChange={(e) =>
                setPostType(e.target.value as 'offer' | 'announcement' | 'market_update')
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
            >
              <option value="offer">offer</option>
              <option value="announcement">announcement</option>
              <option value="market_update">market_update</option>
            </select>
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-300">Post Text</label>
          <textarea
            rows={4}
            required
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="e.g. Festive 10% off on Swiggy Gourmet orders this weekend — seeking UPI and credit card co-marketing partners."
            className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 text-sm text-slate-100 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none"
          />
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">
              Valid Until (optional)
            </label>
            <input
              type="datetime-local"
              value={validUntil}
              onChange={(e) => setValidUntil(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
            />
          </div>

          <label className="flex items-center gap-2 self-end pb-2 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={runSync}
              onChange={(e) => setRunSync(e.target.checked)}
              className="rounded border-slate-600 bg-slate-950 text-emerald-500"
            />
            Route inline (wait for Gemini judge before returning)
          </label>
        </div>

        <div className="flex items-center justify-end gap-3 pt-2">
          <button
            type="submit"
            disabled={createPostMut.isPending || !text.trim()}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
          >
            {createPostMut.isPending && <VectorMiniPulse color="#020617" />}
            {createPostMut.isPending ? 'Publishing & Routing...' : 'Publish Post'}
          </button>
        </div>
      </form>

      {createPostMut.error && <ErrorState error={createPostMut.error} />}

      {createPostMut.data && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-4 text-sm">
          <div className="font-semibold text-emerald-300">
            Post published: <span className="font-mono">{createPostMut.data.id}</span> (status:{' '}
            {createPostMut.data.status}, {createPostMut.data.notification_count} notified)
          </div>
          <div className="mt-2 flex gap-3 text-xs">
            <Link
              to={`/inspector?post=${encodeURIComponent(createPostMut.data.id)}`}
              className="font-medium text-emerald-200 underline"
            >
              Open in Routing Inspector →
            </Link>
            <Link to="/feed" className="text-slate-300 underline">
              View in Feed
            </Link>
          </div>
        </div>
      )}
    </div>
  )
}
