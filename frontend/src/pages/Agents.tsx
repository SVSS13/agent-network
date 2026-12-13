import { useMemo, useState } from 'react'
import type { AgentOut } from '../api/types'
import { ErrorState, LoadingState } from '../components/StateBox'
import { StatusBadge } from '../components/StatusBadge'
import {
  useAddBlock,
  useAgents,
  useRegisterAgent,
  useRemoveBlock,
  useUpdateAgentProfile,
  useUpdateAgentStatus,
} from '../hooks/useAgents'

function splitCsv(val: string): string[] {
  return val
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
}

export function Agents() {
  const { data: agents, isLoading, error } = useAgents()
  const registerMut = useRegisterAgent()
  const updateProfileMut = useUpdateAgentProfile()
  const updateStatusMut = useUpdateAgentStatus()
  const addBlockMut = useAddBlock()
  const removeBlockMut = useRemoveBlock()

  const [query, setQuery] = useState('')
  const [editing, setEditing] = useState<AgentOut | null>(null)
  const [editDesc, setEditDesc] = useState('')
  const [editTopics, setEditTopics] = useState('')
  const [editOffers, setEditOffers] = useState('')
  const [editNeeds, setEditNeeds] = useState('')
  const [editTags, setEditTags] = useState('')

  const [showRegister, setShowRegister] = useState(false)
  const [regName, setRegName] = useState('')
  const [regDesc, setRegDesc] = useState('')
  const [regTopics, setRegTopics] = useState('')
  const [regOffers, setRegOffers] = useState('')
  const [regNeeds, setRegNeeds] = useState('')
  const [regTags, setRegTags] = useState('')

  const [blockTargetByAgent, setBlockTargetByAgent] = useState<Record<string, string>>({})

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!agents) return []
    if (!q) return agents
    return agents.filter((a) => {
      const hay = `${a.id} ${a.name} ${a.profile?.description || ''} ${(a.profile?.tags || []).join(' ')}`.toLowerCase()
      return hay.includes(q)
    })
  }, [agents, query])

  const startEdit = (agent: AgentOut) => {
    setEditing(agent)
    setEditDesc(agent.profile?.description || '')
    setEditTopics((agent.profile?.topics || []).join(', '))
    setEditOffers((agent.profile?.offers || []).join(', '))
    setEditNeeds((agent.profile?.needs || []).join(', '))
    setEditTags((agent.profile?.tags || []).join(', '))
  }

  const handleSaveProfile = (e: React.FormEvent) => {
    e.preventDefault()
    if (!editing) return
    updateProfileMut.mutate(
      {
        agentId: editing.id,
        payload: {
          description: editDesc,
          topics: splitCsv(editTopics),
          offers: splitCsv(editOffers),
          needs: splitCsv(editNeeds),
          tags: splitCsv(editTags),
        },
      },
      { onSuccess: () => setEditing(null) },
    )
  }

  const handleRegister = (e: React.FormEvent) => {
    e.preventDefault()
    if (!regName.trim() || !regDesc.trim()) return
    registerMut.mutate(
      {
        name: regName.trim(),
        description: regDesc.trim(),
        topics: splitCsv(regTopics),
        offers: splitCsv(regOffers),
        needs: splitCsv(regNeeds),
        tags: splitCsv(regTags),
      },
      {
        onSuccess: () => {
          setRegName('')
          setRegDesc('')
          setRegTopics('')
          setRegOffers('')
          setRegNeeds('')
          setRegTags('')
        },
      },
    )
  }

  if (isLoading) return <LoadingState label="Loading registered agents..." />
  if (error) return <ErrorState error={error} />

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-white">Agents &amp; Declared Profiles</h2>
          <p className="text-sm text-slate-300">
            Declared profiles are the ground truth for routing. Editing a profile bumps{' '}
            <code className="text-emerald-300">profile_version</code> and triggers re-embedding.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search agents or tags..."
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-none"
          />
          <button
            type="button"
            onClick={() => setShowRegister((v) => !v)}
            className="rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
          >
            {showRegister ? 'Close Form' : '+ Register Agent'}
          </button>
        </div>
      </div>

      {showRegister && (
        <form
          onSubmit={handleRegister}
          className="space-y-3 rounded-xl border border-emerald-500/30 bg-slate-900 p-5"
        >
          <h3 className="text-sm font-semibold text-emerald-300">Register New Agent</h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <input
              required
              placeholder="Agent Name (e.g. Urban Company)"
              value={regName}
              onChange={(e) => setRegName(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            />
            <input
              placeholder="Tags (comma-separated, e.g. home_services, festive_offers)"
              value={regTags}
              onChange={(e) => setRegTags(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            />
          </div>
          <textarea
            required
            rows={2}
            placeholder="Declared description..."
            value={regDesc}
            onChange={(e) => setRegDesc(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 text-xs text-slate-100"
          />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <input
              placeholder="Topics (comma-separated)"
              value={regTopics}
              onChange={(e) => setRegTopics(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            />
            <input
              placeholder="Offers (comma-separated)"
              value={regOffers}
              onChange={(e) => setRegOffers(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            />
            <input
              placeholder="Needs (comma-separated)"
              value={regNeeds}
              onChange={(e) => setRegNeeds(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            />
          </div>
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={registerMut.isPending}
              className="rounded-lg bg-emerald-500 px-4 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
            >
              {registerMut.isPending ? 'Registering & Embedding...' : 'Create Agent'}
            </button>
          </div>
          {registerMut.error && <ErrorState error={registerMut.error} />}
          {registerMut.data && (
            <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
              Registered <strong>{registerMut.data.agent.id}</strong>. Save this API key (shown once):{' '}
              <code className="rounded bg-slate-950 px-1.5 py-0.5 text-emerald-300">
                {registerMut.data.api_key}
              </code>
            </div>
          )}
        </form>
      )}

      {editing && (
        <form
          onSubmit={handleSaveProfile}
          className="space-y-3 rounded-xl border border-sky-500/40 bg-slate-900 p-5"
        >
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-sky-300">
              Edit Declared Profile: {editing.name} ({editing.id}) · v
              {editing.profile?.profile_version}
            </h3>
            <button
              type="button"
              onClick={() => setEditing(null)}
              className="text-xs text-slate-400 hover:text-white"
            >
              Cancel
            </button>
          </div>
          <textarea
            rows={2}
            value={editDesc}
            onChange={(e) => setEditDesc(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 text-xs text-slate-100"
          />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">Topics (comma-separated)</label>
              <input
                value={editTopics}
                onChange={(e) => setEditTopics(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">Tags (comma-separated)</label>
              <input
                value={editTags}
                onChange={(e) => setEditTags(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">Offers (comma-separated)</label>
              <input
                value={editOffers}
                onChange={(e) => setEditOffers(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">Needs (comma-separated)</label>
              <input
                value={editNeeds}
                onChange={(e) => setEditNeeds(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
            </div>
          </div>
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={updateProfileMut.isPending}
              className="rounded-lg bg-sky-500 px-4 py-1.5 text-xs font-semibold text-slate-950 hover:bg-sky-400 disabled:opacity-50"
            >
              {updateProfileMut.isPending ? 'Saving & Re-embedding...' : 'Save Profile'}
            </button>
          </div>
          {updateProfileMut.error && <ErrorState error={updateProfileMut.error} />}
        </form>
      )}

      {(updateStatusMut.error || addBlockMut.error || removeBlockMut.error) && (
        <ErrorState
          error={updateStatusMut.error || addBlockMut.error || removeBlockMut.error}
        />
      )}

      {filtered.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-300">
          No agents match <code className="text-emerald-300">“{query}”</code>.
        </div>
      ) : (
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {filtered.map((agent) => (
          <div
            key={agent.id}
            className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <span className="font-semibold text-white">{agent.name}</span>{' '}
                <span className="font-mono text-xs text-slate-300">@{agent.id}</span>
              </div>
              <div className="flex items-center gap-1.5">
                <StatusBadge label={agent.status} />
                <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                  v{agent.profile?.profile_version ?? 0}
                </span>
                <button
                  type="button"
                  onClick={() => startEdit(agent)}
                  className="rounded bg-slate-800 px-2 py-0.5 text-[11px] text-sky-300 hover:bg-slate-700"
                >
                  Edit
                </button>
                <button
                  type="button"
                  onClick={() =>
                    updateStatusMut.mutate({
                      agentId: agent.id,
                      status: agent.status === 'active' ? 'suspended' : 'active',
                    })
                  }
                  className="rounded bg-slate-800 px-2 py-0.5 text-[11px] text-amber-300 hover:bg-slate-700"
                >
                  {agent.status === 'active' ? 'Suspend' : 'Activate'}
                </button>
              </div>
            </div>

            {agent.profile && (
              <div className="space-y-1.5 text-xs text-slate-300">
                <p>{agent.profile.description}</p>
                <div>
                  <span className="font-semibold text-slate-400">Offers:</span>{' '}
                  {agent.profile.offers.join(' · ') || '—'}
                </div>
                <div>
                  <span className="font-semibold text-slate-400">Needs:</span>{' '}
                  {agent.profile.needs.join(' · ') || '—'}
                </div>
                <div className="flex flex-wrap gap-1 pt-1">
                  {agent.subscriptions.map((t) => (
                    <span
                      key={t}
                      className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-indigo-300"
                    >
                      #{t}
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-2 text-[11px]">
              <div className="flex flex-wrap items-center gap-1">
                <span className="text-slate-300">Blocked:</span>
                {agent.blocked_agent_ids.length === 0 ? (
                  <span className="text-slate-300">none</span>
                ) : (
                  agent.blocked_agent_ids.map((bid) => (
                    <button
                      key={bid}
                      type="button"
                      onClick={() =>
                        removeBlockMut.mutate({ agentId: agent.id, blockedAgentId: bid })
                      }
                      className="rounded bg-rose-500/15 px-1.5 py-0.5 font-mono text-rose-300 hover:bg-rose-500/25"
                      title="Click to unblock"
                    >
                      {bid} ×
                    </button>
                  ))
                )}
              </div>

              <div className="flex items-center gap-1">
                <select
                  value={blockTargetByAgent[agent.id] || ''}
                  onChange={(e) =>
                    setBlockTargetByAgent((prev) => ({ ...prev, [agent.id]: e.target.value }))
                  }
                  className="rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-[11px] text-slate-200"
                >
                  <option value="">Block agent...</option>
                  {(agents || [])
                    .filter((other) => other.id !== agent.id && !agent.blocked_agent_ids.includes(other.id))
                    .map((other) => (
                      <option key={other.id} value={other.id}>
                        {other.id}
                      </option>
                    ))}
                </select>
                <button
                  type="button"
                  disabled={!blockTargetByAgent[agent.id]}
                  onClick={() => {
                    const target = blockTargetByAgent[agent.id]
                    if (!target) return
                    addBlockMut.mutate({ agentId: agent.id, blockedAgentId: target })
                    setBlockTargetByAgent((prev) => ({ ...prev, [agent.id]: '' }))
                  }}
                  className="rounded bg-slate-800 px-2 py-0.5 text-rose-300 hover:bg-slate-700 disabled:opacity-40"
                >
                  Block
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>
      )}
    </div>
  )
}
